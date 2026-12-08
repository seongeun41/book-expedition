"""소장 어댑터 (T07, decisions.md D15 '호출 절차').

ISBN마다 libSrchByBook(지역) 1건 → 소장 도서관 중 **범위 안**(`in_scope`, `d4l_code` 있음, 반경 이내)인 곳만
bookExist(`isbn13`, `libCode`). 하루 캐시·호출 수 카운터·키 마스킹은 `d4l.CachedD4LClient`가 맡는다.

- 결과에 없는 (도서관, ISBN) 조합은 '소장하지 않음'이다.
- `availability`는 (library_id, isbn) 순. 호출은 1단계 libSrchByBook (ISBN × 구 코드), 2단계 bookExist
  (ISBN × 범위 안 소장 도서관)를 `d4l.parallel_map`으로 `D4L_CONCURRENCY`개까지 동시에 부른다 (R7).
  결과는 입력 순서로 모으므로 순차 실행과 같다. 1이면 순차.
- 휴관 여부는 보지 않는다 (D13-2: 휴관 도서관도 소장 조회는 한다).
- 응답 필드는 아직 실제 API로 검증되지 않았다 (D15). 없는 필드·숫자 문자열에 관대하게 읽는다.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from .config import get_setting
from .d4l import D4LClient, D4LError, parallel_map, response_error
from .models import Availability, Library, Work
from .router import haversine_km

MOCK_REGION = "MOCK"
_YES = {"Y", "YES", "TRUE", "1"}


@dataclass(frozen=True)
class HoldingsResult:
    availability: list[Availability]
    as_of: date
    calls_today: int


DEFAULT_REGION = "31"  # 경기도
DEFAULT_DTL_REGION = "31021,31022,31023"  # 성남시 수정·중원·분당구 (도서관이 구 코드로 등록됨, 31020은 0건)


DISTRICT_NAMES = {"31021": "수정구", "31022": "중원구", "31023": "분당구"}  # 정보나루 성남 구 코드


def region_param_sets(region: dict[str, str], addresses: list[str] | None = None) -> list[dict[str, str]]:
    """dtl_region에 쉼표로 여러 코드가 있으면 코드마다 한 벌씩.

    `addresses`(반경 안 도서관 주소)를 주면 그 도서관들이 있는 구 코드만 남긴다 (호출 수 절약).
    """
    dtl = region.get("dtl_region")
    if not dtl or "," not in dtl:
        return [region]
    codes = [c for c in dtl.split(",") if c]
    if addresses:
        needed = [c for c in codes if DISTRICT_NAMES.get(c) and any(DISTRICT_NAMES[c] in a for a in addresses)]
        codes = needed or codes
    return [{**region, "dtl_region": code} for code in codes]


def region_params(mode: str) -> dict[str, str]:
    """libSrchByBook 지역 파라미터. fixture면 목업 지역, live면 설정 `D4L_REGION`·`D4L_DTL_REGION`."""
    m = (mode or "").strip().lower()
    if m == "fixture":
        return {"region": MOCK_REGION}
    if m == "live":
        # 기본값: 경기도 31 / 성남시 구 코드 31021·31022·31023 (매뉴얼 65쪽, 2026-12-01 실제 조회로 확인).
        # 쉼표로 여러 구 코드를 주면 조회 때 각각 불러 합친다.
        region = get_setting("D4L_REGION", DEFAULT_REGION).strip()
        dtl_region = get_setting("D4L_DTL_REGION", DEFAULT_DTL_REGION).replace(" ", "")
        if not region or not dtl_region:
            raise D4LError("정보나루 지역 코드(D4L_REGION·D4L_DTL_REGION)가 설정되지 않았습니다")
        return {"region": region, "dtl_region": dtl_region}
    raise ValueError(f"D4L_MODE는 fixture 또는 live: {mode!r}")


# ── 응답 파싱 (관대하게) ────────────────────────────────────────────


def _str(v: Any) -> str:
    return "" if v is None else str(v).strip()


def _yes(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    return _str(v).upper() in _YES


def _resp(payload: dict, endpoint: str) -> dict:
    err = response_error(payload)
    if err:
        raise D4LError(f"{endpoint} 오류: {err}")
    resp = payload.get("response")
    return resp if isinstance(resp, dict) else {}


def parse_lib_codes(payload: dict) -> list[str]:
    """libSrchByBook 응답 → 소장 도서관 코드 (정렬, 중복 제거)."""
    libs = _resp(payload, "libSrchByBook").get("libs") or []
    if isinstance(libs, dict):
        libs = [libs]
    codes: set[str] = set()
    for item in libs:
        lib = item.get("lib", item) if isinstance(item, dict) else None
        if isinstance(lib, dict):
            code = _str(lib.get("libCode"))
            if code:
                codes.add(code)
    return sorted(codes)


def parse_book_exist(payload: dict) -> tuple[bool, bool]:
    """bookExist 응답 → (has_book, loan_available). 소장하지 않으면 대출 가능도 False."""
    result = _resp(payload, "bookExist").get("result") or {}
    if not isinstance(result, dict):
        result = {}
    has = _yes(result.get("hasBook"))
    return has, has and _yes(result.get("loanAvailable"))


# ── 조회 ────────────────────────────────────────────────────────────


class _Counting:
    """캐시 클라이언트가 아닐 때 이번 조회의 호출 수를 센다."""

    def __init__(self, inner: D4LClient):
        self.inner = inner
        self.n = 0
        self._lock = threading.Lock()

    def get(self, endpoint: str, params: dict[str, str]) -> dict:
        with self._lock:
            self.n += 1
        return self.inner.get(endpoint, params)


def _as_of(client: D4LClient, today: date | None) -> date:
    fn = getattr(client, "as_of", None)
    if callable(fn):
        return fn()
    if today is not None:
        return today - timedelta(days=1)
    raise ValueError("기준일을 정할 수 없습니다: 캐시 클라이언트가 아니면 today를 넘겨 주세요")


def libraries_in_range(
    libraries: list[Library], origin: tuple[float, float], radius_km: float
) -> dict[str, list[Library]]:
    """`d4l_code` → 범위 안 도서관들 (in_scope, 코드 있음, 직선거리 <= 반경). 도서관은 id순."""
    out: dict[str, list[Library]] = {}
    for lib in sorted(libraries, key=lambda lb: lb.id):
        if lib.in_scope and lib.d4l_code and haversine_km(origin, (lib.lat, lib.lng)) <= radius_km:
            out.setdefault(lib.d4l_code, []).append(lib)
    return out


def lookup_holdings(
    client: D4LClient,
    works: list[Work],
    libraries: list[Library],
    origin: tuple[float, float],
    radius_km: float,
    region: dict[str, str],
    *,
    today: date | None = None,
) -> HoldingsResult:
    """작품들의 ISBN이 범위 안 도서관에 있는지, 대출 가능한지 (정보나루 전날 기준).

    `today`는 클라이언트에 `as_of()`가 없을 때(캐시 없이 쓸 때)만 쓴다: 기준일 = today − 1일.
    `calls_today`는 캐시 클라이언트면 그날 누적 호출 수, 아니면 이번 조회의 호출 수.
    """
    as_of = _as_of(client, today)
    counted = _Counting(client)
    in_range = libraries_in_range(libraries, origin, radius_km)

    isbns: list[str] = []
    for w in works:
        for isbn in w.isbns:
            if isbn not in isbns:
                isbns.append(isbn)

    rows: list[Availability] = []
    if in_range:  # 범위 안 도서관이 없으면 호출하지 않는다
        addresses = [lib.address for libs in in_range.values() for lib in libs]
        param_sets = region_param_sets(region, addresses)
        # 1단계: (ISBN × 구 코드) libSrchByBook → ISBN별 소장 도서관 코드
        by_book = [(isbn, params) for isbn in isbns for params in param_sets]
        found = parallel_map(
            lambda t: parse_lib_codes(counted.get("libSrchByBook", {"isbn": t[0], **t[1]})), by_book
        )
        codes: dict[str, set[str]] = {isbn: set() for isbn in isbns}
        for (isbn, _), libs in zip(by_book, found):
            codes[isbn].update(libs)
        # 2단계: (ISBN × 범위 안 소장 도서관) bookExist
        pairs = [(isbn, code) for isbn in isbns for code in sorted(c for c in codes[isbn] if c in in_range)]
        exists = parallel_map(
            lambda t: parse_book_exist(counted.get("bookExist", {"isbn13": t[0], "libCode": t[1]})), pairs
        )
        for (isbn, code), (has, loan) in zip(pairs, exists):
            for lib in in_range[code]:
                rows.append(Availability(library_id=lib.id, isbn=isbn, has_book=has, loan_available=loan, as_of=as_of))
    rows.sort(key=lambda a: (a.library_id, a.isbn))

    total = getattr(client, "total_calls_today", None)
    calls = total() if callable(total) else counted.n
    return HoldingsResult(availability=rows, as_of=as_of, calls_today=calls)
