"""T03 도서관 마스터 매칭 (HANDOFF 5장 T03, decisions.md D9·D10·D16·D17). 범위: 경기도 공공도서관 (2026-12-08).

정보나루 libSrch 도서관 목록을 표준데이터 행(data/processed/std_gyeonggi.json)과 맞춘다.
- 매칭 = 같은 시군 안에서 이름 정규화(NFKC, 괄호와 그 안, 공백, 앞머리 '○○시립'·'○○시'·'○○군', '시립'·'군립',
  '경기도교육청○○도서관' → '경기○○교육도서관') 일치. 같은 이름이 정보나루에 하나뿐이면 거리와 무관, 여럿이면 300 m 이내.
- 1:1. 후보 쌍을 (거리, std id, libCode) 순으로 보고 앞에서부터 배정한다 (같은 입력 = 같은 출력).
- live: region=31(경기도 전체) 1건 + 세부 지역 코드(holdings.DISTRICTS 42개)마다 1건. 코드별 결과로 도서관마다
  정보나루 세부 지역 코드(`d4l_dtl_region`)를 적고, 코드별 합집합이 경기 전체와 같은지 보고서에 남긴다. fixture: region=MOCK.
- 호출은 `d4l.make_client`(하루 캐시·호출 수 카운터·키 마스킹)로만 한다. 같은 날 다시 돌리면 정보나루 호출 0건.

사용:
  .venv/Scripts/python scripts/build_master.py --mode live                  # → data/processed/
  .venv/Scripts/python scripts/build_master.py --mode fixture [--out 폴더]   # 목업(성남 19곳). 기본 출력은 임시 폴더

산출물 (--out 폴더):
  library_master.json  표준데이터 행 그대로 + d4l_code, d4l_dtl_region, in_scope(작은도서관 아님 and d4l_code 있음),
                       notice_coverage(site_family == snlib). id순, 키 정렬
  match_report.md      매칭 표 + 예외 표(매칭 안 된 표준데이터 행·정보나루 행과 사유)
종료 코드: 0 공공도서관 전부 매칭 / 3 파일은 썼으나 매칭 안 된 공공도서관 있음(예외 표 확인) / 1 정보나루 오류 / 2 입력 오류
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import re
import sys
import tempfile
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from bookexp.config import PROCESSED, mask  # noqa: E402
from bookexp.d4l import D4LClient, D4LError, FixtureMissing, canonical_key, make_client, response_error  # noqa: E402
from bookexp.holdings import DISTRICTS  # noqa: E402
from bookexp.models import Library  # noqa: E402
from bookexp.router import haversine_km  # noqa: E402

STD = PROCESSED / "std_gyeonggi.json"
STD_FIXTURE = PROCESSED / "std_seongnam.json"  # 목업 libSrch(tests/fixtures/d4l)는 성남 19곳으로 만들었다
DEFAULT_FIXTURE_OUT = pathlib.Path(tempfile.gettempdir()) / "bookexp_master_fixture"
SMALL = "작은도서관"
MAX_DIST_M = 300.0
PAGE_SIZE = "1000"  # 정규 키에서 pageNo·pageSize가 빠지므로(D15) 페이지를 넘기지 않고 한 번에 받는다 (경기 전체 405곳)

# 지역 코드: 경기도 31 (매뉴얼 65쪽), 세부 지역 코드는 holdings.DISTRICTS (2026-12-08 코드별 조회로 확인)
REGION = "31"  # 경기도
QUERIES: dict[str, tuple[list[dict[str, str]], list[dict[str, str]]]] = {
    "live": (
        [{"region": REGION}],
        [{"region": REGION, "dtl_region": code} for code in DISTRICTS],
    ),
    "fixture": ([{"region": "MOCK"}], []),
}
CITY_NAMES = sorted({names[0] for names in DISTRICTS.values()} | {"양평군"})

_BRACKETS = re.compile(r"\([^()]*\)|\[[^\[\]]*\]|\{[^{}]*\}|<[^<>]*>|〈[^〈〉]*〉|《[^《》]*》|「[^「」]*」")
_STRAY = re.compile(r"[()\[\]{}<>〈〉《》「」\s]+")


_CITY_PREFIX = re.compile(
    "^(?:" + "|".join(sorted((c[:-1] for c in CITY_NAMES), key=len, reverse=True)) + ")(?:시립|군립|시|군)")
_EDU = re.compile(r"^경기도교육청(.+)도서관$")  # 정보나루 '경기도교육청성남도서관' = 표준데이터 '경기성남교육도서관'


def norm_name(name: str | None) -> str:
    """NFKC → 괄호와 그 안 → 공백 → 앞머리 '○○시립'·'○○시'·'○○군' → '시립'·'군립' → 교육청 도서관 이름 → 소문자."""
    t = unicodedata.normalize("NFKC", name or "")
    prev = None
    while prev != t:  # 중첩 괄호까지 벗긴다
        prev, t = t, _BRACKETS.sub("", t)
    t = _STRAY.sub("", t)
    t = _CITY_PREFIX.sub("", t)
    t = t.replace("시립", "").replace("군립", "")
    t = _EDU.sub(r"경기\1교육도서관", t)
    return t.lower()


def city_of(address: str | None) -> str | None:
    """주소의 시군 이름 (경기도 31개 시군 중). 모르면 None."""
    for tok in (address or "").split()[:3]:
        if tok in CITY_NAMES:
            return tok
    return None


def row_city(row: dict) -> str | None:
    """표준데이터 행의 시군: region('경기도 성남시') 또는 주소."""
    parts = _str(row.get("region")).split()
    return parts[1] if len(parts) > 1 and parts[1] in CITY_NAMES else city_of(row.get("address"))


EXCLUDED = {norm_name("판교대장도서관"): "표준데이터에 없어 v1 제외 (D9)"}
# 표준데이터 이름 → 정보나루 이름 (정규화해도 다른 곳만, 2026-12-01 실제 목록으로 확인)
ALIASES = {
    norm_name(std): norm_name(d4l)
    for std, d4l in (
        ("경기성남교육도서관", "경기도교육청성남도서관"),
        # 2026-12-08 경기 전체 매칭에서 이름만 다르고 같은 곳(주소 같음, 좌표 20 m 안)으로 확인한 것
        ("서수원도서관", "수원시립서수원지식정보도서관"),
        ("안양어린이도서관", "안양시립어린이도서관"),
        ("경기평생교육학습관", "경기도교육청평생학습관"),
        ("솔빛도서관", "파주시립금촌3동솔빛도서관"),
        ("안산미디어도서관", "안산시 미디어도서관"),
        ("포천시립중앙도서관", "면암중앙도서관"),
        ("목동이음터도서관", "화성시립동탄목동이음터도서관"),
    )
}


# ── 정보나루 응답 ───────────────────────────────────────────────────


def _str(v: Any) -> str:
    return "" if v is None else str(v).strip()


def _float(v: Any) -> float | None:
    try:
        f = float(_str(v))
    except ValueError:
        return None
    return f if math.isfinite(f) and f != 0.0 else None


def _int(v: Any) -> int | None:
    digits = re.sub(r"[^0-9]", "", _str(v))
    return int(digits) if digits else None


@dataclass(frozen=True)
class D4LLib:
    code: str
    name: str
    address: str
    lat: float | None
    lng: float | None

    @property
    def name_norm(self) -> str:
        return norm_name(self.name)

    @property
    def city(self) -> str | None:
        return city_of(self.address)

    @property
    def coords(self) -> tuple[float, float] | None:
        return None if self.lat is None or self.lng is None else (self.lat, self.lng)


def parse_libs(payload: dict) -> tuple[list[D4LLib], int | None]:
    """libSrch 응답 → (도서관 목록, numFound). 오류 응답이면 D4LError. 없는 필드에 관대하다."""
    err = response_error(payload)
    if err:
        raise D4LError(f"libSrch 오류: {err}")
    resp = payload["response"]
    raw = resp.get("libs") or []
    if isinstance(raw, dict):  # 하나뿐일 때 목록이 아닌 경우 대비
        raw = [raw]
    out: list[D4LLib] = []
    for item in raw:
        lib = item.get("lib", item) if isinstance(item, dict) else None
        if not isinstance(lib, dict):
            continue
        code = _str(lib.get("libCode"))
        if not code:
            continue
        out.append(
            D4LLib(
                code=code,
                name=_str(lib.get("libName")),
                address=_str(lib.get("address")),
                lat=_float(lib.get("latitude")),
                lng=_float(lib.get("longitude")),
            )
        )
    return out, _int(resp.get("numFound"))


def collect(
    client: D4LClient, queries: list[dict[str, str]], per_query: dict[str, list[D4LLib]] | None = None
) -> tuple[dict[str, D4LLib], list[str]]:
    """queries 순서대로 libSrch를 불러 libCode 기준으로 합친다 (먼저 받은 것 우선).

    `per_query`를 주면 정규 키 → 그 요청이 돌려준 도서관 목록을 채운다 (세부 지역 코드 확인용).
    """
    libs: dict[str, D4LLib] = {}
    warnings: list[str] = []
    for q in queries:
        got, num = parse_libs(client.get("libSrch", {**q, "pageNo": "1", "pageSize": PAGE_SIZE}))
        if num is not None and num > len(got):
            warnings.append(
                f"libSrch `{canonical_key(q)}`: numFound {num} > 받은 {len(got)}곳 — 일부 누락 가능 (pageSize {PAGE_SIZE})"
            )
        if per_query is not None:
            per_query[canonical_key(q)] = got
        for lib in got:
            libs.setdefault(lib.code, lib)
    return libs, warnings


# ── 매칭 ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Match:
    std_id: str
    code: str
    d4l_name: str
    dist_m: float


@dataclass(frozen=True)
class MatchResult:
    master: list[dict]
    matches: dict[str, Match]  # std id → 매칭
    std_unmatched: list[tuple[dict, str]]  # (표준데이터 행, 사유), id순
    d4l_unmatched: list[tuple[D4LLib, str]]  # (정보나루 행, 사유), libCode순
    libs: list[D4LLib]  # libCode순
    queries: list[str]  # 부른 libSrch 정규 키 (부른 순서)
    warnings: list[str]
    districts: list["DistrictCheck"] = ()  # 세부 지역 코드별 확인 (live)
    region_codes: set[str] = frozenset()  # 시도 전체 조회(region만)가 돌려준 libCode

    @property
    def public_ids(self) -> list[str]:
        return [r["id"] for r in self.master if r.get("std_type") != SMALL]

    @property
    def missing_public(self) -> list[str]:
        return [i for i in self.public_ids if i not in self.matches]


@dataclass(frozen=True)
class DistrictCheck:
    code: str
    names: tuple[str, ...]  # holdings.DISTRICTS의 주소 이름
    codes: tuple[str, ...]  # 이 코드로 나온 libCode
    mismatched: tuple[str, ...]  # 정보나루 주소에 이름이 없는 도서관 ('이름|주소')


def _row_coords(row: dict) -> tuple[float, float] | None:
    lat, lng = _float(row.get("lat")), _float(row.get("lng"))
    return None if lat is None or lng is None else (lat, lng)


def _dist_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    return haversine_km(a, b) * 1000.0


def match(std_rows: list[dict], libs: list[D4LLib]) -> dict[str, Match]:
    """이름 정규화 일치 쌍을 (거리, std id, libCode) 순으로 1:1 배정.

    정보나루 좌표는 주소가 같아도 수백 m~10 km 어긋나는 곳이 있다 (2026-12-01: 표준데이터·경기 API 좌표는
    서로 10 m 안으로 맞는데 정보나루만 다름). 그래서 같은 이름이 정보나루에 하나뿐이면 거리와 무관하게 맞추고,
    같은 이름이 여럿일 때만 300 m 조건으로 고른다. 거리는 보고서에 남긴다. 경기 전체에는 '중앙도서관'처럼
    시군마다 있는 이름이 많아, 이름 비교는 같은 시군 안에서만 한다.
    """
    pairs: list[tuple[float, str, str, str]] = []
    for row in std_rows:
        rc = _row_coords(row)
        rn = norm_name(row.get("std_name"))
        names = {rn, ALIASES.get(rn, rn)}  # 별칭은 대체가 아니라 추가 후보
        city = row_city(row)
        # 같은 시군만 (정보나루 주소가 없으면 시군을 모르므로 후보로 둔다)
        same = [lib for lib in libs if lib.name_norm in names and (city is None or lib.city in (None, city))]
        for lib in same:
            d = _dist_m(rc, lib.coords) if rc and lib.coords else float("inf")
            if len(same) == 1 or d <= MAX_DIST_M:
                pairs.append((d, row["id"], lib.code, lib.name))
    pairs.sort()
    out: dict[str, Match] = {}
    taken: set[str] = set()
    for d, sid, code, name in pairs:
        if sid in out or code in taken:
            continue
        out[sid] = Match(std_id=sid, code=code, d4l_name=name, dist_m=d)
        taken.add(code)
    return out


def _nearest(items: list[tuple[float, str, Any]]) -> tuple[float, str, Any] | None:
    return min(items, key=lambda t: (t[0], t[1])) if items else None


def std_reason(row: dict, libs: list[D4LLib], owner: dict[str, str]) -> str:
    """매칭 안 된 표준데이터 행의 사유. owner: libCode → 배정된 std id."""
    rc = _row_coords(row)
    if rc is None:
        return "표준데이터 좌표 없음 (거리 확인 불가)"
    rn = norm_name(row.get("std_name"))
    city = row_city(row)
    same = [lb for lb in libs if lb.name_norm == rn and (city is None or lb.city in (None, city))]
    with_xy = [(_dist_m(rc, lb.coords), lb.code, lb) for lb in same if lb.coords is not None]
    within = [t for t in with_xy if t[0] <= MAX_DIST_M]
    if within:
        d, code, lb = _nearest(within)
        return f"이름·거리({d:.0f} m)는 맞으나 정보나루 {code}가 더 가까운 {owner.get(code, '?')}에 배정됨"
    if with_xy:
        d, code, lb = _nearest(with_xy)
        return f"이름 일치 '{lb.name}'({code})이나 거리 {d:.0f} m > 300 m"
    if same:
        lb = min(same, key=lambda x: x.code)
        return f"이름 일치 '{lb.name}'({lb.code})이나 정보나루 좌표 없음"
    near = _nearest(
        [(d, lb.code, lb) for lb in libs if lb.coords is not None for d in [_dist_m(rc, lb.coords)] if d <= MAX_DIST_M]
    )
    if near:
        d, code, lb = near
        return f"이름 불일치: 300 m 안 정보나루 '{lb.name}'({code}, {d:.0f} m)"
    return "정보나루 목록에 같은 이름도, 300 m 안 도서관도 없음"


def d4l_reason(lib: D4LLib, std_rows: list[dict], matches: dict[str, Match]) -> str:
    """매칭 안 된 정보나루 행의 사유."""
    if lib.name_norm in EXCLUDED:
        return EXCLUDED[lib.name_norm]
    if lib.coords is None:
        return "정보나루 좌표 없음 (거리 확인 불가)"
    rows = [(r, _row_coords(r)) for r in std_rows]
    rows = [(r, xy) for r, xy in rows if xy is not None]
    same = [(_dist_m(lib.coords, xy), r["id"], r) for r, xy in rows if norm_name(r.get("std_name")) == lib.name_norm
            and (lib.city is None or row_city(r) in (None, lib.city))]
    within = [t for t in same if t[0] <= MAX_DIST_M]
    if within:
        d, sid, r = _nearest(within)
        other = matches.get(sid)
        return f"이름·거리({d:.0f} m)는 맞으나 표준데이터 {sid}에 더 가까운 {other.code if other else '?'}가 배정됨"
    if same:
        d, sid, r = _nearest(same)
        return f"이름 일치 표준데이터 '{r['std_name']}'({sid})이나 거리 {d:.0f} m > 300 m"
    near = _nearest([(d, r["id"], r) for r, xy in rows for d in [_dist_m(lib.coords, xy)] if d <= MAX_DIST_M])
    if near:
        d, sid, r = near
        return f"이름 불일치: 300 m 안 표준데이터 '{r['std_name']}'({sid}, {d:.0f} m)"
    return "표준데이터에 같은 이름 없음"


def master_row(row: dict, m: Match | None, dtl: dict[str, str] | None = None) -> dict:
    out = dict(row)
    code = m.code if m else None
    out["d4l_code"] = code
    out["d4l_dtl_region"] = (dtl or {}).get(code) if code else None
    out["in_scope"] = row.get("std_type") != SMALL and code is not None
    out["notice_coverage"] = row.get("site_family") == "snlib"
    return out


def build(
    client: D4LClient,
    std_rows: list[dict],
    queries: list[dict[str, str]],
    districts: list[dict[str, str]] | tuple = (),
) -> MatchResult:
    """`queries`(시도 전체)로 매칭하고, `districts`(세부 지역 코드마다)로 도서관의 세부 지역 코드를 적는다.

    세부 지역 조회에만 나온 도서관도 합친다 (시도 전체 조회가 잘렸을 때 대비).
    """
    ids = [r["id"] for r in std_rows]
    if len(ids) != len(set(ids)):
        raise ValueError("표준데이터에 중복 id가 있습니다")
    rows = sorted(std_rows, key=lambda r: r["id"])

    by_code, warnings = collect(client, queries)
    region_codes = set(by_code)
    used = [canonical_key(q) for q in queries]
    dtl: dict[str, str] = {}  # libCode → 세부 지역 코드 (처음 나온 코드)
    checks: list[DistrictCheck] = []
    if districts:
        per: dict[str, list[D4LLib]] = {}
        more, w2 = collect(client, list(districts), per)
        warnings += w2
        for q in districts:
            key = canonical_key(q)
            code = q.get("dtl_region", "")
            names = DISTRICTS.get(code, ())
            got = per.get(key, [])
            for lb in got:
                dtl.setdefault(lb.code, code)
            checks.append(DistrictCheck(
                code=code, names=names, codes=tuple(sorted(lb.code for lb in got)),
                mismatched=tuple(f"{lb.name}|{lb.address or '-'}" for lb in sorted(got, key=lambda x: x.code)
                                 if not all(n in lb.address.split() for n in names))))
            used.append(key)
        for code, lib in more.items():
            by_code.setdefault(code, lib)
    matches = match(rows, sorted(by_code.values(), key=lambda lb: lb.code))

    libs = sorted(by_code.values(), key=lambda lb: lb.code)
    master = [master_row(r, matches.get(r["id"]), dtl) for r in rows]
    for r in master:
        Library.model_validate(r)  # 서비스가 읽을 수 있는지 (D10)
    owner = {m.code: sid for sid, m in matches.items()}
    return MatchResult(
        master=master,
        matches=matches,
        std_unmatched=[(r, std_reason(r, libs, owner)) for r in rows if r["id"] not in matches],
        d4l_unmatched=[(lb, d4l_reason(lb, rows, matches)) for lb in libs if lb.code not in owner],
        libs=libs,
        queries=used,
        warnings=warnings,
        districts=checks,
        region_codes=region_codes,
    )


# ── 출력 ────────────────────────────────────────────────────────────


def render_master(result: MatchResult) -> str:
    return json.dumps(result.master, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _cell(v: Any) -> str:
    return _str(v).replace("|", "\\|").replace("\n", " ") or "-"


def _yn(v: bool) -> str:
    return "true" if v else "false"


def render_report(result: MatchResult, *, mode: str, as_of: date) -> str:
    rows = result.master
    public = result.public_ids
    in_scope = [r for r in rows if r["in_scope"]]
    covered = [r for r in in_scope if r["notice_coverage"]]
    n_small = len(rows) - len(public)
    origin = "목업 — MOCK_ 코드, 실제 정보나루 코드 아님" if mode == "fixture" else "정보나루 실제 응답"
    n_dist = len(result.districts)
    shown = result.queries[: len(result.queries) - n_dist]
    queries = ", ".join(f"`{q}`" for q in shown) + (f" + 세부 지역 코드 {n_dist}건" if n_dist else "")
    lines = [
        "# 도서관 마스터 매칭 보고 (T03)",
        "",
        f"- 모드: `{mode}` ({origin})",
        f"- 정보나루 libSrch: {queries} — 조회일 {as_of.isoformat()} (하루 캐시)",
        f"- 정보나루 도서관 {len(result.libs)}곳 (libCode 기준), 표준데이터 {len(rows)}행 (공공 {len(public)}, 작은도서관 {n_small})",
        "- 매칭 기준: 같은 시군 안에서 이름 정규화(공백·괄호·앞머리 '○○시립'·'○○시'·'○○군'·'시립'·'군립' 제거, "
        "'경기도교육청○○도서관' = '경기○○교육도서관', 별칭 표) 일치, 1:1. "
        "같은 이름이 정보나루에 여럿일 때만 좌표 300 m 조건. 정보나루 좌표 오차가 커서 거리는 참고로만 남기고, "
        "계획에는 표준데이터 좌표를 쓴다 (경기데이터드림 좌표와 대부분 10 m 안으로 일치)",
        f"- **공공도서관 매칭 {len(public) - len(result.missing_public)}/{len(public)}** · "
        f"in_scope {len(in_scope)}곳 (그중 notice_coverage {len(covered)}곳)",
        "",
    ]
    if result.warnings:
        lines += ["## 경고", ""] + [f"- {w}" for w in result.warnings] + [""]
    cities: dict[str, list[dict]] = {}
    for r in rows:
        cities.setdefault(_str(r.get("region")) or "-", []).append(r)
    if len(cities) > 1:
        lines += ["## 시군별", "", "| 시군 | 공공도서관 | 매칭(in_scope) |", "|---|---:|---:|"]
        lines += [f"| {c} | {len(rs)} | {sum(x['in_scope'] for x in rs)} |" for c, rs in sorted(cities.items())]
        lines.append("")
    if result.districts:
        union = {c for d in result.districts for c in d.codes}
        lines += [
            "## 세부 지역 코드 확인 (holdings.DISTRICTS)", "",
            f"코드별 합집합 {len(union)}곳 / 시도 전체(region만) {len(result.region_codes)}곳 · "
            f"전체에만 있는 곳 {len(result.region_codes - union)}곳 · 코드별에만 있는 곳 {len(union - result.region_codes)}곳. "
            "주소 불일치는 정보나루 주소에 그 시군·구 이름이 없는 도서관 (등록 코드를 따른다: 마스터 `d4l_dtl_region`).", "",
            "| 코드 | 주소 이름 | 도서관 수 | 주소 불일치 |", "|---|---|---:|---|",
        ]
        lines += [f"| {d.code} | {' '.join(d.names) or '?'} | {len(d.codes)} | {_cell('; '.join(d.mismatched))} |"
                  for d in result.districts]
        lines.append("")

    matched = [r for r in rows if r["id"] in result.matches]
    lines += [
        f"## 매칭된 도서관 ({len(matched)})",
        "",
        "| id | 유형 | 표준데이터 이름 | 정보나루 코드 | 정보나루 이름 | 거리(m) | in_scope | notice_coverage |",
        "|---|---|---|---|---|---:|---|---|",
    ]
    for r in matched:
        m = result.matches[r["id"]]
        lines.append(
            f"| {r['id']} | {_cell(r.get('std_type'))} | {_cell(r.get('std_name'))} | {_cell(m.code)} | "
            f"{_cell(m.d4l_name)} | {m.dist_m:.0f} | {_yn(r['in_scope'])} | {_yn(r['notice_coverage'])} |"
        )
    lines.append("")

    std_public = [(r, why) for r, why in result.std_unmatched if r.get("std_type") != SMALL]
    std_small = [(r, why) for r, why in result.std_unmatched if r.get("std_type") == SMALL]
    lines += [f"## 예외 표 — 매칭 안 된 공공도서관 ({len(std_public)})", ""]
    if std_public:
        lines += ["| id | 이름 | 사유 | in_scope |", "|---|---|---|---|"]
        lines += [f"| {r['id']} | {_cell(r.get('std_name'))} | {_cell(why)} | false |" for r, why in std_public]
    else:
        lines.append("없음.")
    lines += ["", f"## 매칭 안 된 작은도서관 ({len(std_small)}) — D9: v1 범위 밖, in_scope=false", ""]
    if std_small:
        lines += ["| id | 이름 | 사유 |", "|---|---|---|"]
        lines += [f"| {r['id']} | {_cell(r.get('std_name'))} | {_cell(why)} |" for r, why in std_small]
    else:
        lines.append("없음.")
    lines += ["", f"## 매칭 안 된 정보나루 도서관 ({len(result.d4l_unmatched)})", ""]
    if result.d4l_unmatched:
        lines += ["| libCode | 이름 | 주소 | 사유 |", "|---|---|---|---|"]
        lines += [
            f"| {_cell(lb.code)} | {_cell(lb.name)} | {_cell(lb.address)} | {_cell(why)} |"
            for lb, why in result.d4l_unmatched
        ]
    else:
        lines.append("없음.")
    if not any(lb.name_norm in EXCLUDED for lb in result.libs):
        lines += ["", "- 판교대장도서관: libSrch 결과에 없음 (표준데이터에도 없어 v1 제외, D9)."]
    return "\n".join(lines) + "\n"


# ── 실행 ────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="T03 도서관 마스터 매칭 (정보나루 libSrch ↔ 표준데이터)")
    ap.add_argument("--mode", choices=("fixture", "live"), required=True)
    ap.add_argument("--out", type=pathlib.Path, help="출력 폴더 (기본: live → data/processed, fixture → 임시 폴더)")
    ap.add_argument("--std", type=pathlib.Path,
                    help="표준데이터 JSON (기본: live → data/processed/std_gyeonggi.json, fixture → std_seongnam.json)")
    ap.add_argument("--fixture-root", type=pathlib.Path, help="fixture 모드 목업 폴더 (기본 tests/fixtures/d4l)")
    args = ap.parse_args(argv)

    if args.fixture_root and args.mode != "fixture":
        print("--fixture-root는 --mode fixture에서만 씁니다")
        return 2
    args.std = args.std or (STD if args.mode == "live" else STD_FIXTURE)
    if not args.std.exists():
        print(f"표준데이터 파일이 없습니다: {args.std}")
        return 2
    out = args.out or (PROCESSED if args.mode == "live" else DEFAULT_FIXTURE_OUT)
    std_rows = json.loads(args.std.read_text(encoding="utf-8"))
    primary, fallback = QUERIES[args.mode]

    try:
        # fixture 모드 캐시는 실행마다 새 임시 폴더 (목업을 바꿔 가며 돌려도 묵은 캐시를 쓰지 않게)
        with tempfile.TemporaryDirectory(prefix="bookexp_d4l_") as tmp:
            cache_dir = pathlib.Path(tmp) if args.mode == "fixture" else None
            client = make_client(args.mode, cache_dir=cache_dir, fixture_root=args.fixture_root)
            before = client.total_calls_today()
            result = build(client, std_rows, primary, fallback)
            as_of = client.today()
            total = client.total_calls_today()
    except (D4LError, FixtureMissing) as e:
        print(mask(f"정보나루 오류로 멈춤: {e}"))
        return 1

    out.mkdir(parents=True, exist_ok=True)
    master_path, report_path = out / "library_master.json", out / "match_report.md"
    master_path.write_text(render_master(result), encoding="utf-8", newline="\n")
    report_path.write_text(render_report(result, mode=args.mode, as_of=as_of), encoding="utf-8", newline="\n")

    public = result.public_ids
    missing = result.missing_public
    calls = "목업 호출" if args.mode == "fixture" else "정보나루 호출"
    print(
        f"[{args.mode}] 정보나루 도서관 {len(result.libs)}곳 · 공공도서관 매칭 {len(public) - len(missing)}/{len(public)} · "
        f"in_scope {sum(r['in_scope'] for r in result.master)}곳 · {calls} 이번 {total - before}건 (오늘 누계 {total}건)"
    )
    for w in result.warnings:
        print(f"  경고: {w}")
    print(f"→ {master_path}")
    print(f"→ {report_path}")
    if missing:
        reasons = dict((r["id"], why) for r, why in result.std_unmatched)
        print(f"매칭 안 된 공공도서관 {len(missing)}곳 (in_scope=false, match_report.md 예외 표 확인):")
        for i in missing:
            print(f"  - {i}: {reasons.get(i, '')}")
        return 3
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
