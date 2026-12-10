"""책 원정대 데이터 모델 (decisions.md D10, pydantic v2).

- 모든 시각은 Asia/Seoul(KST, UTC+9 고정) 기준 `HH:MM` 문자열.
- 출력에는 실행 시각·난수·UUID를 넣지 않는다. 목록은 정해진 순서로 정렬해 내보낸다.
- `BookRequest`는 `normalize_request()`를 거쳐 `depart_at`이 확정된 뒤 솔버로 간다
  (솔버가 '현재 시각'을 보지 않게 해서 같은 입력 = 같은 출력).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date as Date
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

KST = timezone(timedelta(hours=9), "KST")  # 한국은 서머타임이 없어 고정 오프셋으로 충분

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_HOURS = re.compile(r"^([01]\d|2[0-4]):[0-5]\d-([01]\d|2[0-4]):[0-5]\d$")

MAX_BOOKS = 8
MAX_ISBNS_PER_WORK = 3
DEFAULT_DEPART = "10:00"
MAX_DAYS_AHEAD = 30


def _check_hhmm(v: str | None) -> str | None:
    if v is not None and not _HHMM.match(v):
        raise ValueError(f"시각은 HH:MM 형식이어야 합니다: {v!r}")
    return v


def hhmm_to_min(v: str) -> int:
    h, m = v.split(":")
    return int(h) * 60 + int(m)


def min_to_hhmm(total: int) -> str:
    if not 0 <= total < 24 * 60:
        raise ValueError(f"하루 범위를 벗어난 시각: {total}분")
    return f"{total // 60:02d}:{total % 60:02d}"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ── 요청 ────────────────────────────────────────────────────────────


class BookQuery(_Model):
    title: str = Field(min_length=1)
    author: str | None = None
    publisher: str | None = None
    isbn: str | None = None
    edition_policy: Literal["any", "exact"] = "any"

    @model_validator(mode="after")
    def _exact_needs_isbn(self) -> BookQuery:
        if self.edition_policy == "exact" and not self.isbn:
            raise ValueError("edition_policy='exact'이면 isbn이 필요합니다")
        return self


# 이동 수단 (동률이면 앞쪽 우선): 도보 · 자전거 · 대중교통 · 자동차
MODES = ("walk", "bike", "transit", "car")
Mode = Literal["walk", "bike", "transit", "car"]


class Origin(_Model):
    source: Literal["current", "place", "address", "preset"]
    label: str
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class Constraint(_Model):
    type: Literal["must_visit", "exclude"]
    library_id: str


class BookRequest(_Model):
    books: list[BookQuery] = Field(min_length=1, max_length=MAX_BOOKS)
    origin: Origin
    date: Date
    depart_at: str
    finish_by: str | None = None
    radius_km: float = Field(3.0, ge=1, le=10)
    max_libraries: int = Field(2, ge=1, le=3)
    max_travel_min: int = Field(40, ge=10, le=120)
    transport: list[Mode] = Field(default_factory=lambda: ["walk", "transit"], min_length=1)
    cards: int = Field(1, ge=1, le=4)
    constraints: list[Constraint] = Field(default_factory=list)
    visit_order: list[str] = Field(default_factory=list, max_length=3)  # 이 도서관들을 이 순서로 (다른 곳은 사이사이 가능)

    _v_depart = field_validator("depart_at")(classmethod(lambda cls, v: _check_hhmm(v)))
    _v_finish = field_validator("finish_by")(classmethod(lambda cls, v: _check_hhmm(v)))

    @field_validator("transport")
    @classmethod
    def _canonical_transport(cls, v: list[str]) -> list[str]:
        return sorted(set(v), key=MODES.index)

    @field_validator("constraints")
    @classmethod
    def _canonical_constraints(cls, v: list[Constraint]) -> list[Constraint]:
        uniq = {(c.type, c.library_id): c for c in v}
        return [uniq[k] for k in sorted(uniq)]

    @model_validator(mode="after")
    def _finish_after_depart(self) -> BookRequest:
        if self.finish_by and hhmm_to_min(self.finish_by) <= hhmm_to_min(self.depart_at):
            raise ValueError("finish_by는 depart_at보다 늦어야 합니다")
        if len(set(self.visit_order)) != len(self.visit_order):
            raise ValueError("visit_order에 같은 도서관이 두 번 있습니다")
        if len(self.visit_order) > self.max_libraries:
            raise ValueError("visit_order의 도서관 수가 max_libraries보다 많습니다")
        excluded = {c.library_id for c in self.constraints if c.type == "exclude"}
        if excluded & set(self.visit_order):
            raise ValueError("visit_order에 제외한 도서관이 있습니다")
        return self


def normalize_request(raw: dict[str, Any], now: datetime) -> BookRequest:
    """입력 dict를 확정된 `BookRequest`로 바꾼다.

    - `depart_at`이 없으면: 날짜가 오늘이면 현재 시각을 10분 단위로 올림, 아니면 10:00.
    - `date`가 없으면 오늘. 날짜는 오늘 ~ 오늘+30일.
    `now`는 호출자가 주입한다 (테스트 고정, 솔버는 시각을 보지 않음).
    """
    now = now.astimezone(KST) if now.tzinfo else now.replace(tzinfo=KST)
    data = dict(raw)
    today = now.date()
    if not data.get("date"):  # 날짜를 말하지 않으면 오늘 (서비스의 기본: 오늘·지금)
        data["date"] = today
    day = Date.fromisoformat(str(data["date"])) if not isinstance(data.get("date"), Date) else data["date"]
    if not today <= day <= today + timedelta(days=MAX_DAYS_AHEAD):
        raise ValueError(f"날짜는 오늘({today})부터 {MAX_DAYS_AHEAD}일 안이어야 합니다: {day}")
    if not data.get("depart_at"):
        if day == today:
            total = math.ceil((now.hour * 60 + now.minute + (1 if now.second or now.microsecond else 0)) / 10) * 10
            if total >= 24 * 60:
                raise ValueError("오늘은 남은 시간이 없습니다")
            data["depart_at"] = min_to_hhmm(total)
        else:
            data["depart_at"] = DEFAULT_DEPART
    data["date"] = day
    return BookRequest.model_validate(data)


# ── 책 ──────────────────────────────────────────────────────────────


class WorkDisplay(_Model):
    title: str
    author: str
    publisher: str = ""
    year: str = ""
    cover: str | None = None


class Work(_Model):
    work_id: str
    title_norm: str
    author_norm: str
    isbns: list[str] = Field(max_length=MAX_ISBNS_PER_WORK)
    display: WorkDisplay

    @staticmethod
    def make_id(title_norm: str, author_norm: str) -> str:
        return "w-" + hashlib.sha1(f"{title_norm}|{author_norm}".encode()).hexdigest()[:10]


# ── 도서관 ──────────────────────────────────────────────────────────


class Hours(_Model):
    """값: "HH:MM-HH:MM" | "closed"(원본 00:00~00:00) | None(정보 없음)."""

    weekday: str | None = None
    sat: str | None = None
    sun: str | None = None
    holiday: str | None = None

    @field_validator("weekday", "sat", "sun", "holiday")
    @classmethod
    def _check(cls, v: str | None) -> str | None:
        if v is not None and v != "closed" and not _HOURS.match(v):
            raise ValueError(f"운영시간 형식 오류: {v!r}")
        return v

    def get(self, slot: str) -> str | None:
        return getattr(self, slot)


class Library(BaseModel):
    """std_gyeonggi.json 필드 + D10 추가 필드. 데이터 파일의 여분 필드(hours_raw 등)는 받아 둔다."""

    model_config = ConfigDict(extra="allow")

    id: str
    d4l_code: str | None = None
    d4l_dtl_region: str | None = None  # 정보나루 세부 지역 코드 (libSrch 코드별 조회에서 이 도서관이 나온 코드)
    std_name: str
    std_type: str
    region: str
    address: str = ""
    lat: float
    lng: float
    homepage: str | None = None
    phone: str | None = None
    site_family: str | None = None
    site_path: str | None = None
    loan_limit: int | None = None
    loan_days: int | None = None
    hours: Hours = Field(default_factory=Hours)
    regular_rule: str = ""
    rooms: dict[str, Any] = Field(default_factory=dict)
    std_as_of: str | None = None
    loan_hours: Hours | None = None
    rooms_closed_weekdays: list[str] = Field(default_factory=list)  # 매주 자료실 휴실 요일 (이용시간 안내)
    rooms_rest_known: bool = True  # False: 출처에 매주 자료실 휴실 요일 칸이 없음 → 계획에 '방문 전 확인' 경고 (D26)
    hours_source: str | None = None  # 자료실 시간·휴관일 출처 이름 (예: '경기데이터드림') — 휴실 사유에 붙인다
    in_scope: bool = False
    notice_coverage: bool = False
    name_city: bool = False  # 경기도 안에 같은 이름 도서관이 있음 → 보이는 이름에 시군을 붙인다 (런타임이 채움)

    @property
    def name(self) -> str:
        """사용자에게 보이는 이름. 같은 이름이 여러 시군에 있으면 '중앙도서관(수원시)'처럼 시군을 붙인다."""
        return f"{self.std_name}({self.region.split()[-1]})" if self.name_city else self.std_name

    @property
    def is_children(self) -> bool:
        """어린이도서관 (site_path가 c로 시작: cpg·cjw) — D14 children_room 판정용."""
        return bool(self.site_path) and self.site_path.startswith("c")


# ── 휴관·소장 ───────────────────────────────────────────────────────


class ClosureEvent(_Model):
    library_id: str
    date: Date
    scope: Literal["all", "rooms", "children_room"]
    type: Literal["regular", "holiday", "temporary", "short_hours", "special_service"]
    hours: str | None = None
    note: str = ""
    source_url: str | None = None
    posted_at: Date | None = None
    confidence: float = Field(1.0, ge=0, le=1)


class Availability(_Model):
    library_id: str
    isbn: str
    has_book: bool
    loan_available: bool
    as_of: Date


class DayStatus(_Model):
    library_id: str
    date: Date
    borrowable: bool
    loan_window: tuple[str, str] | None = None
    reasons: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


# ── 결과 ────────────────────────────────────────────────────────────


class VisitBook(_Model):
    work_id: str
    isbn: str


class Visit(_Model):
    library_id: str
    library_name: str
    arrive_at: str
    mode: Mode
    leg_min: int  # 직전 지점(출발지 또는 앞 도서관)에서 이 도서관까지
    books: list[VisitBook] = Field(default_factory=list)
    leg_source: Literal["estimate", "kakao"] = "estimate"  # kakao = 카카오 길찾기 (자동차: 카카오모빌리티, 그 밖: 카카오맵)
    wait_min: int = 0  # 자료실이 열기 전에 도착하면 기다리는 시간 (arrive_at은 대출을 시작하는 시각)


def plan_signature(visits: list[Visit]) -> str:
    """방문 목록의 고정 서명 (D10: sha1(정렬 키를 고정한 visits JSON)[:12])."""
    payload = json.dumps(  # leg_source는 기본값(estimate)이면 빼서 이전 서명과 같게 둔다
        [v.model_dump(mode="json", exclude={k for k, d in (("leg_source", "estimate"), ("wait_min", 0))
                                            if getattr(v, k) == d} or None) for v in visits],
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


class Plan(_Model):
    plan_id: Literal["A", "B", "C"]
    label: str
    signature: str
    visits: list[Visit]
    books_got: int
    books_missing: list[str] = Field(default_factory=list)
    travel_min: int
    reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    radius_km: float


class MissingBook(_Model):
    work_id: str
    cause: Literal["not_held", "on_loan", "closed_only", "capacity"]
    detail: str = ""
    library_ids: list[str] = Field(default_factory=list)


class Excluded(_Model):
    library_id: str
    library_name: str
    reason: str
    source_url: str | None = None
    works_held: list[str] = Field(default_factory=list)


class RadiusSuggestion(_Model):
    radius_km: float
    extra_books: int
    library_ids: list[str] = Field(default_factory=list)


class Disambiguation(_Model):
    query: str
    options: list[Work]


class PlanSet(_Model):
    request: BookRequest
    plans: list[Plan] = Field(default_factory=list, max_length=3)
    missing: list[MissingBook] = Field(default_factory=list)
    excluded: list[Excluded] = Field(default_factory=list)
    radius_suggestion: RadiusSuggestion | None = None
    disambiguation: list[Disambiguation] | None = None
    data_as_of: Date | None = None
    warnings: list[str] = Field(default_factory=list)
    no_plan_reasons: list[str] = Field(default_factory=list)  # 안이 0개일 때만: 왜 없는지와 무엇을 풀면 되는지 (R3)
