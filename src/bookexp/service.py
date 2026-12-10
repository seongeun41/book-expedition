"""실행 조립: 요청 정규화 → 책 해석 → 소장 조회 → 솔버 → 문구 (T17이 쓰는 한 곳).

모드(`D4L_MODE`)에 따라 데이터 파일을 고른다.
- fixture: tests/fixtures/의 목업 마스터·공지·출발지 (개발·테스트 전용)
- live   : data/processed/library_master.json(T03), data/processed/library_hours.json, data/origins.json
  휴관·자료실 판정은 공공데이터만 쓴다 (D26): 표준데이터 정기 휴관 + 경기데이터드림 자료실 시간·휴관일
  (+ 경기 API에 없는 도서관은 정보나루 자료실 시간). 도서관 홈페이지 달력·공지 대장은 기본으로 읽지 않는다
  — 도서관 승낙을 받은 뒤 `closures_dir`로 넘길 때만 쓴다.
live에서 파일이 없거나 정보나루가 실패하면 오류로 끝낸다 (목업으로 바꾸지 않음, D15).
"""
from __future__ import annotations

import json
import pathlib
import re
from collections import Counter

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Callable

from .books import resolve_books
from .closures.resolver import Resolver, load_closures
from .config import DATA, FIXTURES, PROCESSED, get_setting
from .d4l import CachedD4LClient, make_client
from .format import calendar_events, format_planset, summarize_for_memo
from .holdings import lookup_holdings, region_params
from .models import KST, BookQuery, DayStatus, Hours, Library, PlanSet, Work, normalize_request
from .router import KakaoCarRouter, Router, StraightLineRouter, haversine_km, make_router
from .solver import MAX_CANDIDATES, Solver


@dataclass(frozen=True)
class Paths:
    master: pathlib.Path
    closures_dir: pathlib.Path | None  # None: 공지 대장 없이 공공데이터 정기 규칙만 (D26)
    origins: pathlib.Path


PATHS = {
    "fixture": Paths(FIXTURES / "library_master.mock.json", FIXTURES / "closures", FIXTURES / "origins.mock.json"),
    "live": Paths(PROCESSED / "library_master.json", None, DATA / "origins.json"),
}


LIBRARY_HOURS = PROCESSED / "library_hours.json"
SOURCE_NAMES = {"gg": "경기데이터드림", "d4l": "도서관 정보나루", "snlib": "성남시도서관 홈페이지",
                "homepage": "도서관 홈페이지"}


def apply_hours(libraries: list[Library], path: pathlib.Path) -> list[Library]:
    """data/processed/library_hours.json(scripts/build_hours.py, D23·D26)의 자료실 시간·매주 휴실 요일을 덧입힌다."""
    conf = json.loads(path.read_text(encoding="utf-8")).get("libraries", {})
    out = []
    for lb in libraries:
        e = conf.get(lb.id)
        if e:
            update: dict[str, Any] = {"rooms_closed_weekdays": list(e.get("rooms_closed_weekdays") or []),
                                      "rooms_rest_known": bool(e.get("rooms_rest_known", True)),
                                      "hours_source": "·".join(SOURCE_NAMES.get(s, s) for s in e.get("sources") or [])
                                      or None}
            lh = e.get("loan_hours") or {}
            if any(v is not None for v in lh.values()):
                update["loan_hours"] = Hours(**lh)
            lb = lb.model_copy(update=update)
        out.append(lb)
    return out


LEDGER_NOTE = "휴관·휴실 정보: 성남시도서관 홈페이지 달력·휴관 공지 기준 (확인일 {checked}). 방문 전 도서관 공지를 확인하세요."
OFFICIAL_NOTE = ("휴관·자료실 정보: 전국도서관표준데이터·경기데이터드림·도서관 정보나루{homepage} 기준{checked}. "
                 "임시 휴관은 반영되지 않으니 방문 전 도서관 공지를 확인하세요.")


HOMEPAGE_NOTE_PART = "(공공데이터에 없는 일부 도서관은 도서관 홈페이지)"


def hours_uses_homepage(path: pathlib.Path | None) -> bool:
    """library_hours.json이 도서관 홈페이지 확인값(D34)을 쓰는지."""
    if path is None or not path.exists():
        return False
    return "homepage" in (json.loads(path.read_text(encoding="utf-8")).get("sources") or {})


def hours_checked_date(path: pathlib.Path | None) -> str:
    """library_hours.json의 확인일 (없으면 빈 문자열)."""
    if path is None or not path.exists():
        return ""
    return json.loads(path.read_text(encoding="utf-8")).get("checked_at") or ""


def latest_checked_date(paths: list[pathlib.Path]) -> date | None:
    """운영자 확인 대장(형식 2)의 coverage에서 가장 늦은 확인일 (rechecked_at, 없으면 checked_at). D20 T16 보완."""
    best: date | None = None
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        for c in data.get("coverage", []):
            v = c.get("rechecked_at") or c.get("checked_at")
            if v:
                d = date.fromisoformat(v)
                best = d if best is None or d > best else best
    return best


NEAR_KM = 10.0  # 도서관 이름 일부로 찾을 때 출발지에서 이 거리 안만 (요청 반경 최대값과 같음)


class ServiceError(RuntimeError):
    """사용자에게 그대로 보여 줄 수 있는 오류 (키·내부 경로 없음)."""


# 입력 검증 오류를 한국어 한 줄로 (R4). 필드 → 안내 문구. 표에 없으면 "입력값을 확인해 주세요: {필드}".
FIELD_HINTS = {
    "radius_km": "반경은 1~10km로 넣어 주세요",
    "max_libraries": "방문할 도서관 수는 1~3곳으로 넣어 주세요",
    "max_travel_min": "이동 시간 상한은 10~120분으로 넣어 주세요",
    "transport": "이동 수단은 walk(도보)·bike(자전거)·transit(대중교통)·car(자동차) 중에서 골라 주세요",
    "depart_at": "출발 시각은 HH:MM(예: 10:00)으로 넣어 주세요",
    "finish_by": "도착 마감 시각은 HH:MM(예: 15:00)으로 넣어 주세요",
    "cards": "도서관 카드는 1~4장으로 넣어 주세요",
    "books": "책은 1~8권까지 넣어 주세요",
    "visit_order": "방문 순서는 서로 다른 도서관 3곳까지 넣어 주세요",
    "date": "날짜는 YYYY-MM-DD(예: 2026-12-18)로 넣어 주세요",
    "origin": "출발지는 저장된 이름이나 {label, lat, lng}로 넣어 주세요",
}


def korean_validation_error(e) -> str:
    """pydantic ValidationError → 한국어 한 줄 (영어 원문·URL 없음)."""
    errs = e.errors()
    first = errs[0] if errs else {}
    loc = [str(x) for x in first.get("loc", ())]
    field = loc[0] if loc else ""
    if field in FIELD_HINTS:
        return FIELD_HINTS[field]
    msg = str(first.get("msg", ""))
    if msg.startswith("Value error, "):  # 우리 검증기가 낸 한국어 문장
        return msg[len("Value error, "):]
    return f"입력값을 확인해 주세요: {field or '요청'}"


MAX_BOOKS_TEXT = 8


def book_from_text(b: Any) -> Any:
    """책 하나를 dict로. 글자 "제목 / 저자"는 제목과 저자로 나눈다.

    빌더 도구 카드가 books를 글자만 통과시켜서, 동명이서를 고른 뒤 저자를 넘길 길이 이것뿐이다.
    """
    if not isinstance(b, str):
        return b
    title, sep, author = b.partition(" / ")
    if sep and title.strip() and author.strip():
        return {"title": title.strip(), "author": author.strip()}
    return {"title": b}


def precheck_request(data: dict[str, Any]) -> None:
    """모델 검증 전에 자주 틀리는 입력을 한국어로 막는다."""
    books = data.get("books") or []
    if not books:
        raise ServiceError("빌릴 책 제목을 한 권 이상 알려 주세요")
    if len(books) > MAX_BOOKS_TEXT:
        raise ServiceError(f"한 번에 {MAX_BOOKS_TEXT}권까지 찾을 수 있습니다. 지금 {len(books)}권입니다")
    day = data.get("date")
    if isinstance(day, str):
        try:
            date.fromisoformat(day)
        except ValueError:
            raise ServiceError(f"날짜는 YYYY-MM-DD(예: 2026-12-18)로 넣어 주세요: '{day}'") from None


@dataclass
class Runtime:
    mode: str
    client: CachedD4LClient
    libraries: list[Library]
    resolver: Resolver
    router: Router
    region: dict[str, str]
    origins: dict[str, dict[str, Any]]
    clock: Callable[[], datetime]
    notes: list[str] = field(default_factory=list)


def load_runtime(
    mode: str | None = None,
    *,
    clock: Callable[[], datetime] | None = None,
    cache_dir: pathlib.Path | None = None,
    router: Router | None = None,
    closures_dir: pathlib.Path | None = None,
    hours_json: pathlib.Path | None = LIBRARY_HOURS,
) -> Runtime:
    mode = (mode or get_setting("D4L_MODE", "live")).lower()
    if mode not in PATHS:
        raise ServiceError(f"D4L_MODE는 fixture 또는 live여야 합니다: {mode!r}")
    paths = PATHS[mode]
    clock = clock or (lambda: datetime.now(KST))
    if not paths.master.exists():
        raise ServiceError("도서관 마스터가 아직 없습니다 (정보나루 도서관 코드 매칭 T03 필요)")
    libraries = [Library.model_validate(r) for r in json.loads(paths.master.read_text(encoding="utf-8"))]
    if hours_json is not None and hours_json.exists():
        libraries = apply_hours(libraries, hours_json)
    same_name = Counter(lb.std_name for lb in libraries if lb.in_scope)
    for lb in libraries:
        lb.name_city = same_name[lb.std_name] > 1
    cdir = closures_dir or paths.closures_dir
    closure_files = sorted(p for p in cdir.glob("*.json")) if cdir is not None and cdir.exists() else []
    notes: list[str] = []
    if closure_files:
        events, coverage = load_closures(closure_files)
        resolver = Resolver(events, coverage)
        checked = latest_checked_date(closure_files)
        if checked:
            notes.append(LEDGER_NOTE.format(checked=checked.isoformat()))
    else:
        resolver = Resolver(coverage=None, warn_regular_only=False)  # 같은 내용을 OFFICIAL_NOTE로 한 번만
        checked = hours_checked_date(hours_json)
        notes.append(OFFICIAL_NOTE.format(checked=f" (확인일 {checked})" if checked else "",
                                          homepage=HOMEPAGE_NOTE_PART if hours_uses_homepage(hours_json) else ""))
    origins = {}
    if paths.origins.exists():
        origins = json.loads(paths.origins.read_text(encoding="utf-8")).get("origins", {})
    return Runtime(
        mode=mode,
        client=make_client(mode, cache_dir=cache_dir, clock=clock),
        libraries=libraries,
        resolver=resolver,
        router=router or make_router(mode, clock=clock),
        region=region_params(mode),
        origins=origins,
        clock=clock,
        notes=notes,
    )


@dataclass
class PlanResult:
    planset: PlanSet
    works: dict[str, Work]
    text: str
    share: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "planset": self.planset.model_dump(mode="json"),
            "works": {k: w.model_dump(mode="json") for k, w in self.works.items()},
            # 안마다 카카오 도구에 그대로 넘길 값: 나에게 보내기(200자 이내), 톡캘린더 일정(방문·반납 예정일)
            "share": self.share,
        }


def _bare_city(city: str) -> str:
    """'수원시' → '수원', '연천군' → '연천' (두 글자 이름은 그대로)."""
    city = city.strip()
    return city[:-1] if len(city) > 2 and city[-1] in "시군" else city


def _city_qualified(ref: str) -> list[tuple[str, str]]:
    """시군을 붙인 도서관 이름을 (이름, 시군) 후보로 나눈다. 시군은 '시·군'을 뗀 형태."""
    out = []
    m = re.fullmatch(r"(.+?)\s*[(（]\s*(.+?)\s*[)）]", ref)
    if m:
        out.append((m.group(1).strip(), _bare_city(m.group(2))))
    parts = ref.split(maxsplit=1)
    if len(parts) == 2:
        out.append((parts[1].strip(), _bare_city(parts[0])))
    return out


class TripService:
    def __init__(self, rt: Runtime):
        self.rt = rt
        self.libs = {lb.id: lb for lb in rt.libraries}
        # 카카오 길찾기가 있으면 탐색은 직선거리 추정으로, 고른 안만 실제 경로로 다시 잰다 (호출·시간 절약)
        search = StraightLineRouter() if isinstance(rt.router, KakaoCarRouter) else None
        self.solver = Solver(rt.router, rt.resolver, search_router=search)

    # ── 입력 정리 ──

    def _origin(self, origin: Any) -> dict[str, Any]:
        """출발지 좌표. 현재 위치는 받은 좌표 그대로. 장소 이름은 저장된 출발지 → 카카오 장소 검색 순으로 찾고,
        찾으면 모델이 만든 좌표보다 검색 좌표를 쓴다 (같은 이름이면 같은 좌표)."""
        if isinstance(origin, str):
            origin = {"source": "preset", "label": origin}
        origin = dict(origin)
        label = str(origin.get("label") or "").strip()
        preset = self.rt.origins.get(label)
        place = getattr(self.rt.router, "place", None)
        if origin.get("source") != "current" and not (preset and preset.get("lat") is not None) and place:
            found = place(label)
            if found:
                origin.update(source="place", lat=found["lat"], lng=found["lng"])
                return origin
        if origin.get("lat") is None or origin.get("lng") is None:
            preset = self.rt.origins.get(origin.get("label", ""))
            if not preset or preset.get("lat") is None:
                known = ", ".join(sorted(self.rt.origins)) or "없음"
                raise ServiceError(f"출발지 '{origin.get('label')}'의 좌표를 모릅니다. 장소 검색으로 좌표를 찾아 "
                                   f"{{label, lat, lng}}로 넘겨 주세요. 저장된 출발지: {known}")
            origin.update(source="preset", lat=preset["lat"], lng=preset["lng"])
        return origin

    def library_ref(self, ref: str, origin: tuple[float, float] | None = None) -> str:
        """도서관 id 또는 이름('중앙도서관', '중앙', '판교어린이') → id. 여러 곳에 맞으면 오류로 후보를 알려 준다.

        경기도에는 '중앙도서관'처럼 시군마다 있는 이름이 있다. 출발지(`origin`)를 알면 이름이 같은 곳 중 가장
        가까운 곳을, 이름 일부만 맞으면 출발지에서 최대 반경(NEAR_KM) 안의 곳만 후보로 본다.
        """
        ref = str(ref).strip()
        if ref in self.libs:
            return ref
        scoped = sorted((lb for lb in self.rt.libraries if lb.in_scope), key=lambda lb: lb.id)
        try:
            return self._library_ref_in(ref, scoped, origin)
        except ServiceError as first:
            # 시군을 붙인 이름: 후보 안내 형식 '중앙도서관(수원시)', '수원 중앙도서관', '수원시 중앙도서관'
            for name, city in _city_qualified(ref):
                in_city = [lb for lb in scoped if _bare_city(lb.region.split()[-1]) == city]
                if in_city and name:
                    return self._library_ref_in(name, in_city, origin)
            raise first

    def _library_ref_in(self, ref: str, scoped: list[Library], origin: tuple[float, float] | None) -> str:

        def dist(lb: Library) -> float:
            return haversine_km(origin, (lb.lat, lb.lng)) if origin is not None else 0.0

        def ambiguous(hits: list[Library]) -> ServiceError:
            names = ", ".join(sorted(f"{lb.std_name}({lb.region.split()[-1]})" for lb in hits))
            return ServiceError(f"'{ref}'에 해당하는 도서관이 여러 곳입니다: {names}")

        for want in (ref, ref + "도서관"):
            exact = [lb for lb in scoped if lb.std_name == want]
            if len(exact) == 1 or (exact and origin is not None):
                return min(exact, key=lambda lb: (dist(lb), lb.id)).id
            if exact:
                raise ambiguous(exact)
        hits = [lb for lb in scoped if ref and ref in lb.std_name]
        if len(hits) > 1 and origin is not None:
            hits = [lb for lb in hits if dist(lb) <= NEAR_KM] or hits
        if len(hits) == 1:
            return hits[0].id
        if hits:
            raise ambiguous(hits)
        raise ServiceError(f"모르는 도서관: '{ref}' (list_libraries로 이름 확인)")

    def normalize(self, raw: dict[str, Any]):
        data = dict(raw)
        precheck_request(data)
        data["books"] = [book_from_text(b) for b in data.get("books", [])]
        data["origin"] = self._origin(data.get("origin", ""))
        here = (data["origin"]["lat"], data["origin"]["lng"])
        data["constraints"] = [{**c, "library_id": self.library_ref(c["library_id"], here)}
                               for c in data.get("constraints") or []]
        if data.get("visit_order"):
            data["visit_order"] = [self.library_ref(x, here) for x in data["visit_order"]]
            data["max_libraries"] = max(int(data.get("max_libraries", 2)), len(data["visit_order"]))
        return normalize_request(data, self.rt.clock())

    def route_legs(self, plan, origin) -> list[dict[str, Any]]:
        """안의 구간 목록 (빌더의 카카오맵 길찾기 도구에 그대로 넘길 좌표·수단)."""
        out, prev = [], {"name": origin.label, "lat": origin.lat, "lng": origin.lng}
        for v in plan.visits:
            lb = self.libs[v.library_id]
            here = {"name": lb.name, "lat": lb.lat, "lng": lb.lng}
            out.append({"from": prev, "to": here, "mode": v.mode, "minutes": v.leg_min, "source": v.leg_source})
            prev = here
        return out

    def _nearby(self, origin: tuple[float, float], radius_km: float, excluded: set[str]) -> list[Library]:
        libs = [lb for lb in self.rt.libraries if lb.in_scope and lb.id not in excluded
                and haversine_km(origin, (lb.lat, lb.lng)) <= radius_km + 1e-9]
        libs.sort(key=lambda lb: (haversine_km(origin, (lb.lat, lb.lng)), lb.id))
        return libs[:MAX_CANDIDATES]

    # ── 도구 ──

    def resolve(self, titles: list[Any]):
        queries = [BookQuery.model_validate(book_from_text(t)) for t in titles]
        return resolve_books(self.rt.client, queries)

    def plan(self, raw: dict[str, Any], radius_km: float | None = None) -> PlanResult:
        if radius_km is not None:
            raw = {**raw, "radius_km": radius_km}
        req = self.normalize(raw)
        resolved = resolve_books(self.rt.client, req.books)
        origin = (req.origin.lat, req.origin.lng)
        excluded = {c.library_id for c in req.constraints if c.type == "exclude"}
        memo: dict[float, list] = {}

        def availability(r: float):
            if r not in memo:
                memo[r] = lookup_holdings(self.rt.client, resolved.works, self._nearby(origin, r, excluded),
                                          origin, r, self.rt.region).availability
            return memo[r]

        def probe(r: float, work_ids: list[str]):
            """못 빌린 작품만, 반경 r 안에서 (반경 확장 미리 보기 — 호출을 크게 줄인다)."""
            sub = [w for w in resolved.works if w.work_id in set(work_ids)]
            return lookup_holdings(self.rt.client, sub, self._nearby(origin, r, excluded),
                                   origin, r, self.rt.region).availability

        ps = self.solver.solve(
            req, resolved.works, self.rt.libraries, availability,
            data_as_of=self.rt.client.as_of(), calls_today=self.rt.client.total_calls_today,
            disambiguation=resolved.disambiguation, probe_fn=probe,
        )
        extra = [f"'{t}'을(를) 찾지 못했습니다" for t in resolved.unresolved] + self.rt.notes
        if extra:
            ps = ps.model_copy(update={"warnings": ps.warnings + extra})
        works = {w.work_id: w for w in resolved.works}
        for d in resolved.disambiguation:
            for w in d.options:
                works.setdefault(w.work_id, w)
        text = format_planset(ps, works, self.libs)  # 동명이서 선택지는 format_planset이 이미 넣는다
        share = [{"plan_id": p.plan_id, "memo": summarize_for_memo(p, works, self.libs, req.date),
                  "calendar_events": calendar_events(p, self.libs, req.date),
                  "route_legs": self.route_legs(p, req.origin)} for p in ps.plans]
        return PlanResult(planset=ps, works=works, text=text, share=share)

    def library_status(self, library_id: str, day: str | date | None = None) -> DayStatus:
        lib = self.libs[self.library_ref(library_id)]
        if not day:  # 날짜를 말하지 않으면 오늘
            day = self.rt.clock().astimezone(KST).date()
        if not isinstance(day, date):
            try:
                day = date.fromisoformat(day)
            except ValueError:
                raise ServiceError(f"날짜는 YYYY-MM-DD(예: 2026-12-18)로 넣어 주세요: '{day}'") from None
        return self.rt.resolver.status(lib, day)
