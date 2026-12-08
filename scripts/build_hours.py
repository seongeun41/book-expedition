"""자료실(대출) 시간·매주 휴실 요일·공휴일 휴실을 공공데이터로 만든다 (decisions.md D23·D26).

기본(D26, 공식 데이터만):
- 경기데이터드림 '경기도 공공도서관 현황' API — 자료실·열람실 시간과 휴관일이 따로 있음 (주 출처)
- 경기 API에 없는 도서관(수내 등)은 도서관 정보나루 libSrch의 operatingTime에서 자료실 시간만 채운다.
  정보나루에는 '매주 자료실 휴실 요일'이 없으므로 rooms_rest_known=false로 남겨 계획에 "방문 전 확인" 경고를 단다.

도서관 홈페이지(D34): 경기 API·정보나루 모두에 자료실 시간이 없는 도서관만, sources/homepage_hours.yaml의
사람이 확인한 값(use: true)으로 채운다. 페이지를 자동 해석하지 않는다 (scripts/check_homepage_hours.py가 원문 문장 변화만 본다).
--homepage-fill: 경기 API를 다시 부르지 않고 지금 library_hours.json의 빈 곳만 홈페이지 확인값으로 채운다.

--with-snlib: 성남시도서관 홈페이지 이용시간(sources/snlib.yaml)과 합친다. 도서관 승낙을 받은 뒤에만 쓴다 (D26).
합치는 규칙 (헛걸음을 막는 쪽으로): 시간이 다르면 더 좁은 창, 매주 휴실 요일은 합집합, 공휴일 휴실은 한쪽이라도.

범위: 경기도 공공도서관 (library_master.json의 in_scope). 경기 API 행은 같은 시군 안에서 이름(build_master.norm_name·별칭)으로
맞추고, 같은 이름이 여럿이면 좌표가 가장 가까운 것(300 m 안). 맞춘 결과는 보고서 첫 표에 남긴다.

사용: .venv/Scripts/python scripts/build_hours.py [--month 2026-12] [--sigun 성남시] [--with-snlib]
산출물: data/processed/library_hours.json, data/processed/library_hours_report.md
"""
from __future__ import annotations

import argparse
import glob
import os
from collections import Counter
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")

import yaml  # noqa: E402

from bookexp.gg import _TIME, GGError, fetch_libraries, library_hours  # noqa: E402
from bookexp.models import KST  # noqa: E402
from bookexp.router import haversine_km  # noqa: E402

MASTER = ROOT / "data" / "processed" / "library_master.json"
SNLIB_YAML = ROOT / "sources" / "snlib.yaml"
HOMEPAGE_YAML = ROOT / "sources" / "homepage_hours.yaml"
D4L_CACHE = ROOT / "data" / "processed" / "cache" / "d4l"
OUT = ROOT / "data" / "processed" / "library_hours.json"
REPORT = ROOT / "data" / "processed" / "library_hours_report.md"
WEEKDAY_CHARS = "월화수목금토일"
NEAR_M = 100  # 이름 포함 + 좌표로 맞출 때의 거리 상한 (m)
SOURCE_LABEL = {"gg": "경기", "d4l": "정보나루", "snlib": "snlib", "homepage": "홈페이지"}
HOMEPAGE_SOURCE = "도서관 홈페이지 이용시간 안내 (공공데이터에 자료실 시간이 없는 도서관만, 사람이 확인, D34)"


def d4l_confirmed(path: pathlib.Path = HOMEPAGE_YAML) -> set[str]:
    """정보나루 운영시간('자료실' 표시 없음)이 홈페이지 자료실 시간과 같다고 확인한 도서관 id (d4l_matches: true)."""
    if not path.exists():
        return set()
    conf = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {e["library_id"] for e in conf.get("libraries") or [] if e.get("d4l_matches")}


def load_homepage(path: pathlib.Path = HOMEPAGE_YAML) -> dict[str, dict]:
    """홈페이지 확인값 중 use: true인 것만 {library_id: 항목}."""
    if not path.exists():
        return {}
    conf = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {e["library_id"]: {**e, "checked_at": conf.get("checked_at")}
            for e in conf.get("libraries") or [] if e.get("use")}


def _span(v: str | None) -> tuple[int, int] | None:
    if not v or v == "closed":
        return None
    a, b = v.split("-")
    return int(a[:2]) * 60 + int(a[3:]), int(b[:2]) * 60 + int(b[3:])


def _fmt(s: int, e: int) -> str:
    return f"{s // 60:02d}:{s % 60:02d}-{e // 60:02d}:{e % 60:02d}"


def _hm(m: re.Match) -> str:
    return f"{int(m.group(1)):02d}:{m.group(2)}-{int(m.group(3)):02d}:{m.group(4)}"


def merge_slot(gg: str | None, sn: str | None) -> tuple[str | None, str | None]:
    """(합친 값, 충돌 설명)."""
    if gg == "closed" or sn == "closed":
        return "closed", None if gg == sn or None in (gg, sn) else f"경기 {gg} / snlib {sn} → 휴실"
    if gg is None or sn is None or gg == sn:
        return gg or sn, None
    a, b = _span(gg), _span(sn)
    s, e = max(a[0], b[0]), min(a[1], b[1])
    if s >= e:
        return "closed", f"경기 {gg} / snlib {sn} → 겹치는 시간 없음, 휴실로 처리"
    return _fmt(s, e), f"경기 {gg} / snlib {sn} → {_fmt(s, e)} (더 좁은 쪽)"


# ── 정보나루 libSrch operatingTime ──────────────────────────────────

_LOAN_ROOM = re.compile(r"종합자료실|일반자료실|문헌정보실|자료실")
_CHILD_ROOM = re.compile(r"어린이|유아|아동")


def parse_d4l_operating(text: str, children: bool = False,
                        unlabeled_ok: bool = False) -> tuple[str | None, str | None]:
    """'어린이자료실: 평일 09:00~18:00, 주말 09:00~18:00 / 종합자료실: 평일 09:00~22:00, 주말 09:00~18:00 / …'
    → 대출 자료실의 (평일, 주말). 어린이도서관이면 어린이자료실, 아니면 종합(일반)자료실을 고른다."""
    chosen = None
    for seg in re.split(r"\s*/\s*", text or ""):
        m = re.match(r"\s*([^0-9:]+?)\s*:\s*(.*)$", seg)
        if not m or not _LOAN_ROOM.search(m.group(1)):
            continue
        if bool(_CHILD_ROOM.search(m.group(1))) == children:
            chosen = m.group(2)
            break
        chosen = chosen or m.group(2)
    if chosen is None and unlabeled_ok and text and "열람실" not in text:
        # '자료실' 표시가 없는 운영시간. 도서관 홈페이지의 자료실 시간과 같다고 사람이 확인한 도서관만 (D34)
        chosen = text
    if chosen is None:
        return None, None
    wk = re.search(r"평일[^0-9]{0,6}" + _TIME, chosen)
    we = re.search(r"(?:주말|토\s*[·,]?\s*일)[^0-9]{0,6}" + _TIME, chosen)
    if wk is None and we is None:
        one = re.search(_TIME, chosen)
        return (_hm(one), _hm(one)) if one else (None, None)
    return (_hm(wk) if wk else None), (_hm(we) if we else None)


def _libsrch_payloads(client=None) -> list[dict]:
    """경기도 전체 libSrch 응답 (build_master와 같은 요청 — 같은 날이면 캐시). 못 부르면 가장 최근 하루 캐시."""
    from bookexp.holdings import DEFAULT_REGION

    try:
        if client is None:
            from bookexp.d4l import make_client
            client = make_client("live")
        return [client.get("libSrch", {"region": DEFAULT_REGION, "pageNo": "1", "pageSize": "1000"})]
    except Exception as e:  # noqa: BLE001 — 키 없음·한도 초과·네트워크: 캐시로 대신한다
        print(f"정보나루 libSrch 호출 실패 — 최근 캐시를 씁니다 ({type(e).__name__})")
    days = sorted(glob.glob(str(D4L_CACHE / "*" / "libSrch")))
    return [json.loads(pathlib.Path(f).read_text(encoding="utf-8"))["response"]
            for f in sorted(glob.glob(str(pathlib.Path(days[-1]) / "*.json")))] if days else []


def d4l_operating(payloads: list[dict]) -> dict[str, dict]:
    """libCode → {operatingTime, closed} (libSrch 응답들에서)."""
    out: dict[str, dict] = {}
    for p in payloads:
        for item in (p.get("response") or {}).get("libs") or []:
            lib = item.get("lib", item) if isinstance(item, dict) else {}
            code = str(lib.get("libCode") or "")
            if code:
                out.setdefault(code, {"operatingTime": lib.get("operatingTime") or "",
                                      "closed": lib.get("closed") or ""})
    return out


# ── 합치기 ──────────────────────────────────────────────────────────


def merge(gg_row: dict | None, sn_entry: dict | None, month: int, d4l: dict | None = None,
          children: bool = False, hp: dict | None = None) -> dict:
    slots = {"weekday": None, "sat": None, "sun": None, "holiday": None}
    conflicts: list[str] = []
    sources: list[str] = []
    weekly: set[str] = set()
    gg = library_hours(gg_row, month) if gg_row else None
    sn_lh = (sn_entry or {}).get("loan_hours") or {}
    base: dict[str, str | None] = {}
    d4l_note = None
    homepage_note = None
    if gg:
        sources.append("gg")
        weekly |= set(gg.weekly_closed)
        base = {"weekday": gg.weekday, "sat": gg.weekend, "sun": gg.weekend,
                "holiday": "closed" if gg.holiday_closed else None}
    elif d4l and d4l.get("operatingTime"):
        wk, we = parse_d4l_operating(d4l["operatingTime"], children, bool(d4l.get("unlabeled_ok")))
        if wk or we:
            sources.append("d4l")
            base = {"weekday": wk, "sat": we, "sun": we, "holiday": None}
            d4l_note = re.sub(r"\s+", " ", f"{d4l['operatingTime']} / 휴관 {d4l.get('closed', '')}")[:200]
    if not sources and hp and any(v is not None for v in (hp.get("loan_hours") or {}).values()):
        sources.append("homepage")  # 공공데이터가 없을 때만 (D34)
        base = dict(hp["loan_hours"])
        weekly |= set(hp.get("rooms_closed_weekdays") or [])
        homepage_note = f"{hp.get('note', '')} ({hp['url']}, 확인일 {hp.get('checked_at')})"[:300]
    if sn_entry and any(v is not None for v in sn_lh.values()):
        sources.append("snlib")
    weekly |= set((sn_entry or {}).get("rooms_closed_weekdays") or [])
    for k in slots:
        val, why = merge_slot(base.get(k), sn_lh.get(k))
        slots[k] = val
        if why:
            conflicts.append(f"{k}: {why}")
    return {
        "loan_hours": slots,
        "rooms_closed_weekdays": sorted(weekly, key=WEEKDAY_CHARS.index),
        # 매주 자료실 휴실 요일을 아는 출처(경기 휴관일 칸, snlib 이용시간)가 있었는지
        "rooms_rest_known": bool(gg) or "homepage" in sources
                            or bool(sn_entry and "rooms_closed_weekdays" in sn_entry),
        "sources": sources,
        "conflicts": conflicts,
        "gg_note": gg.note if gg else None,
        "d4l_note": d4l_note,
        "homepage_note": homepage_note,
        "snlib_note": (sn_entry or {}).get("loan_hours_note"),
    }


# ── 경기 API 행 ↔ 마스터 ────────────────────────────────────────────


def match_gg(gg_rows: list[dict], master: dict[str, dict]) -> tuple[dict[str, dict], list[str]]:
    """(마스터 id → 경기 API 행, 맞추지 못한 경기 API 행 이름). 같은 시군 + 정규화 이름(별칭·앞머리 시군 이름 뗀
    이름 포함), 1:1.

    같은 이름이 여럿이면 좌표 거리 300 m 안에서 가까운 순. 같은 입력이면 같은 결과 (후보 정렬 키 고정).
    """
    from build_master import ALIASES, MAX_DIST_M, norm_name, row_city

    def keys(name: str | None, city: str) -> set[str]:
        """정규화 이름과, 같은 시군 안이므로 앞머리 시군 이름('용인중앙도서관' → '중앙도서관')을 뗀 이름."""
        n = norm_name(name)
        stem = city[:-1]
        out = {n, ALIASES.get(n, n)}
        return out | {k[len(stem):] for k in out if stem and k.startswith(stem) and len(k) > len(stem) + 3}

    pairs: list[tuple[float, str, int]] = []
    for i, g in enumerate(gg_rows):
        city = (g.get("SIGUN_NM") or "").strip()
        gk = keys(g.get("LIBRRY_NM"), city)
        same = [r for r in master.values() if row_city(r) == city and gk & keys(r.get("std_name"), city)]
        for r in same:
            try:
                d = haversine_km((float(g["REFINE_WGS84_LAT"]), float(g["REFINE_WGS84_LOGT"])),
                                 (r["lat"], r["lng"])) * 1000
            except (KeyError, TypeError, ValueError):
                d = float("inf")
            if len(same) == 1 or d <= MAX_DIST_M:
                pairs.append((d, r["id"], i))
    pairs.sort()
    out: dict[str, dict] = {}
    used: set[int] = set()
    for _, lid, i in pairs:
        if lid in out or i in used:
            continue
        out[lid] = gg_rows[i]
        used.add(i)
    # 둘째 단계: 이름이 한쪽에 들어 있고('다원이음터도서관' ⊂ '동탄다원이음터도서관') 좌표가 NEAR_M 안이면 같은 도서관 (D34)
    near: list[tuple[float, str, int]] = []
    for i, g in enumerate(gg_rows):
        if i in used:
            continue
        city = (g.get("SIGUN_NM") or "").strip()
        gn = norm_name(g.get("LIBRRY_NM"))
        for r in master.values():
            if r["id"] in out or row_city(r) != city:
                continue
            rn = norm_name(r.get("std_name"))
            if len(min(gn, rn, key=len)) < 4 or not (gn in rn or rn in gn):
                continue
            try:
                d = haversine_km((float(g["REFINE_WGS84_LAT"]), float(g["REFINE_WGS84_LOGT"])),
                                 (r["lat"], r["lng"])) * 1000
            except (KeyError, TypeError, ValueError):
                continue
            if d <= NEAR_M:
                near.append((d, r["id"], i))
    for _, lid, i in sorted(near):
        if lid in out or i in used:
            continue
        out[lid] = gg_rows[i]
        used.add(i)
    skipped = sorted(f"{g.get('SIGUN_NM', '')} {g.get('LIBRRY_NM', '')}" for i, g in enumerate(gg_rows) if i not in used)
    return out, skipped


def month_check(month: str, hours_path: pathlib.Path = OUT) -> list[str]:
    """표준데이터 정기 규칙만으로는 열림인데, 자료실 시간·휴관일(이 파일)을 더하면 대출 불가인 날 (기획서 1.2 숫자)."""
    import calendar
    from collections import Counter
    from datetime import date

    from bookexp.closures.resolver import Resolver
    from bookexp.models import Library
    from bookexp.service import apply_hours

    y, m = (int(x) for x in month.split("-"))
    std = [Library.model_validate(r) for r in json.loads(MASTER.read_text(encoding="utf-8")) if r.get("in_scope")]
    full = {lb.id: lb for lb in apply_hours(std, hours_path)}
    r = Resolver(coverage=None)
    days = [date(y, m, d) for d in range(1, calendar.monthrange(y, m)[1] + 1)]
    rows, kinds, total, hit_libs = [], Counter(), 0, 0
    for lb in sorted(std, key=lambda x: x.id):
        hit = []
        for d in days:
            st = r.status(full[lb.id], d)
            if r.status(lb, d).borrowable and not st.borrowable:
                hit.append(d.day)
                kinds.update(x.split("(")[0] for x in st.reasons)
        total += len(hit)
        hit_libs += bool(hit)
        rows.append(f"| {lb.std_name} | {', '.join(f'{d}일' for d in hit) or '-'} | {len(hit)} |")
    return ["", f"## 표준데이터로는 열림인데 자료실 기준 대출 불가인 날 ({month})", "",
            f"합계 {total}일, {len(std)}곳 중 {hit_libs}곳. "
            f"이유: {', '.join(f'{k} {v}일' for k, v in sorted(kinds.items()))}", "",
            "| 도서관 | 날짜 | 일수 |", "|---|---|---|", *rows]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="자료실 시간 (경기데이터드림 + 정보나루, 선택: snlib)")
    ap.add_argument("--month", default="2026-12")
    ap.add_argument("--sigun", default=None, help="경기 API를 이 시군만 (기본: 경기도 전체)")
    ap.add_argument("--homepage-fill", action="store_true",
                    help="경기 API를 다시 부르지 않고 지금 파일의 빈 곳만 홈페이지 확인값으로 채운다 (D34)")
    ap.add_argument("--with-snlib", action="store_true",
                    help="성남시도서관 홈페이지 이용시간과 합친다 (도서관 승낙 뒤에만, D26)")
    args = ap.parse_args(argv)
    month = int(args.month.split("-")[1])

    all_rows = json.loads(MASTER.read_text(encoding="utf-8"))
    master = {r["id"]: r for r in all_rows if r.get("in_scope")}
    hp = load_homepage()
    confirmed = d4l_confirmed()
    if args.homepage_fill:
        return homepage_fill(all_rows, hp, month)
    try:
        gg_rows = fetch_libraries(args.sigun)
    except GGError as e:
        print(f"경기데이터드림 실패 — 이전 파일을 그대로 둡니다: {e}")
        return 1
    gg_by_id, skipped = match_gg(gg_rows, master)
    sn = {}
    if args.with_snlib:
        sn = {e["library_id"]: e for e in (yaml.safe_load(SNLIB_YAML.read_text(encoding="utf-8")) or {})["libraries"]}
    missing = [lid for lid in master if lid not in gg_by_id]
    ops = d4l_operating(_libsrch_payloads()) if missing else {}

    from datetime import datetime

    libs = {}
    for lid in sorted(set(master) | set(gg_by_id) | set(sn)):
        row = master.get(lid, {})
        children = str(row.get("site_path") or "").startswith("c") or "어린이" in str(row.get("std_name", ""))
        d4l = ops.get(str(row.get("d4l_code") or ""))
        if d4l and lid in confirmed:
            d4l = {**d4l, "unlabeled_ok": True}
        libs[lid] = merge(gg_by_id.get(lid), sn.get(lid), month, d4l,
                          children=children, hp=hp.get(lid))
    # 정보나루를 못 불러(한도·네트워크) 이번에 비게 된 도서관은 이전 값을 그대로 둔다 (주간 갱신, D35)
    if OUT.exists():
        prev = json.loads(OUT.read_text(encoding="utf-8")).get("libraries", {})
        for lid, v in libs.items():
            if not v["sources"] and (prev.get(lid) or {}).get("sources"):
                libs[lid] = prev[lid]
    sources = {"gg": "경기데이터드림 TBGGIBLLBR (경기도 공공도서관 현황)",
               "d4l": "도서관 정보나루 libSrch operatingTime (경기 API에 없는 도서관만)"}
    if args.with_snlib:
        sources["snlib"] = "성남시도서관 홈페이지 이용시간·휴관일"
    if any("homepage" in v["sources"] for v in libs.values()):
        sources["homepage"] = HOMEPAGE_SOURCE
    payload = {"month": args.month, "checked_at": datetime.now(KST).date().isoformat(), "sources": sources,
               "libraries": libs}
    write_outputs(payload, all_rows, skipped, args.with_snlib)
    return 0


def write_outputs(payload: dict, all_rows: list[dict], skipped: list[str], with_snlib: bool = False) -> None:
    libs = payload["libraries"]
    master = {r["id"]: r for r in all_rows if r.get("in_scope")}
    tmp = OUT.with_suffix(".json.tmp")  # 서버가 읽는 중에 반쯤 쓴 파일을 보지 않게 (주간 갱신, D35)
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8",
                   newline="\n")
    os.replace(tmp, OUT)

    names = {r["id"]: f"{r['std_name']} ({r['region'].split()[-1]})" for r in all_rows}
    intro = ("경기데이터드림 공공도서관 현황 API(자료실 시간·휴관일)를 쓰고, 그 API에 없는 도서관은 "
             "도서관 정보나루 operatingTime으로 자료실 시간만 채운 결과 (공공데이터 우선, D26).")
    n_hp = sum(1 for v in libs.values() if "homepage" in v["sources"])
    if n_hp:
        intro += f" 둘 다 없는 {n_hp}곳은 도서관 홈페이지 이용시간 안내를 사람이 확인한 값으로 채웠다 (D34)."
    if with_snlib:
        intro += " 도서관 홈페이지 이용시간과 합쳤고, 시간이 다르면 더 좁은 쪽을 쓴다."
    counts = Counter(tuple(v["sources"]) for v in libs.values())
    filled = sum(1 for v in libs.values() if any(x is not None for x in v["loan_hours"].values()))
    intro += (f" 대상 {len(master)}곳 중 자료실 시간을 채운 곳 {filled}곳 "
              f"(경기데이터드림 {counts.get(('gg',), 0)}곳, 정보나루 {counts.get(('d4l',), 0)}곳, "
              f"도서관 홈페이지 {counts.get(('homepage',), 0)}곳, 없음 {counts.get((), 0)}곳).")
    lines = [f"# 자료실(대출) 시간 — {payload['month']} (확인일 {payload['checked_at']})", "", intro, "",
             "| 도서관 | 출처 | 평일 | 토 | 일 | 공휴일 | 매주 휴실 | 충돌 |", "|---|---|---|---|---|---|---|---|"]
    for lid, v in libs.items():
        lh = v["loan_hours"]
        rest = "·".join(v["rooms_closed_weekdays"]) or ("-" if v["rooms_rest_known"] else "공공데이터에 없음")
        src = "+".join(SOURCE_LABEL[s] for s in v["sources"]) or "-"
        lines.append(f"| {names.get(lid, lid)} | {src} | {lh['weekday'] or '?'} | "
                     f"{lh['sat'] or '?'} | {lh['sun'] or '?'} | {lh['holiday'] or '?'} | "
                     f"{rest} | {'; '.join(v['conflicts']) or '-'} |")
    lines += ["", "`?` = 공공데이터에 없음 → 계획에서는 운영시간 ∩ 09~18시로 가정하고 경고를 단다."]
    if skipped:
        lines += ["", f"경기 API에만 있고 계획 대상(in_scope)과 맞추지 못한 곳(제외, {len(skipped)}곳): {', '.join(skipped)}"]
    lines += month_check(payload["month"])
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines[4:]))
    print(f"→ {OUT.relative_to(ROOT)}, {REPORT.relative_to(ROOT)}")


def homepage_fill(all_rows: list[dict], hp: dict[str, dict], month: int) -> int:
    """지금 library_hours.json에서 출처가 없는 도서관만 홈페이지 확인값으로 채운다 (경기 API·정보나루를 다시 부르지 않음)."""
    payload = json.loads(OUT.read_text(encoding="utf-8"))
    libs = payload["libraries"]
    filled = []
    for lid, e in hp.items():
        if lid in libs and not libs[lid]["sources"]:
            libs[lid] = merge(None, None, month, None, hp=e)
            filled.append(e["name"])
    if any("homepage" in v["sources"] for v in libs.values()):
        payload["sources"]["homepage"] = HOMEPAGE_SOURCE
    else:
        payload["sources"].pop("homepage", None)
    skipped: list[str] = []
    if REPORT.exists():
        for line in REPORT.read_text(encoding="utf-8").splitlines():
            if line.startswith("경기 API에만 있고"):
                skipped = line.split("): ", 1)[1].split(", ") if "): " in line else []
    write_outputs(payload, all_rows, skipped)
    print(f"홈페이지 확인값으로 채운 곳 {len(filled)}곳: {', '.join(filled) or '-'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
