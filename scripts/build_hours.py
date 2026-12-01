"""자료실(대출) 시간·매주 휴실 요일·공휴일 휴실을 두 출처에서 합친다 (decisions.md D23).

- 공식: 경기데이터드림 '경기도 공공도서관 현황' API (자료실·열람실 시간이 따로 있음)
- 교차 확인: 성남시도서관 홈페이지 이용시간 페이지 (scripts/crawl_snlib.py → sources/snlib.yaml)
합치는 규칙 (헛걸음을 막는 쪽으로):
- 시간이 다르면 더 좁은 창(늦게 여는 쪽·일찍 닫는 쪽)을 쓰고 conflicts에 남긴다
- 매주 휴실 요일은 합집합, 공휴일 휴실은 어느 한쪽이라도 그렇다면 휴실
- 경기 API에 없는 도서관(수내 등)은 snlib 값만 쓴다

사용: .venv/Scripts/python scripts/build_hours.py [--month 2026-12]
산출물: data/processed/library_hours.json, data/processed/library_hours_report.md
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8")

import yaml  # noqa: E402

from bookexp.gg import GGError, fetch_libraries, library_hours  # noqa: E402
from bookexp.models import KST  # noqa: E402

STD = ROOT / "data" / "processed" / "std_seongnam.json"
SNLIB_YAML = ROOT / "sources" / "snlib.yaml"
OUT = ROOT / "data" / "processed" / "library_hours.json"
REPORT = ROOT / "data" / "processed" / "library_hours_report.md"
WEEKDAY_CHARS = "월화수목금토일"


def _span(v: str | None) -> tuple[int, int] | None:
    if not v or v == "closed":
        return None
    a, b = v.split("-")
    return int(a[:2]) * 60 + int(a[3:]), int(b[:2]) * 60 + int(b[3:])


def _fmt(s: int, e: int) -> str:
    return f"{s // 60:02d}:{s % 60:02d}-{e // 60:02d}:{e % 60:02d}"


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


def merge(gg_row: dict | None, sn_entry: dict | None, month: int) -> dict:
    slots = {"weekday": None, "sat": None, "sun": None, "holiday": None}
    conflicts: list[str] = []
    sources: list[str] = []
    weekly: set[str] = set()
    gg = library_hours(gg_row, month) if gg_row else None
    sn_lh = (sn_entry or {}).get("loan_hours") or {}
    if gg:
        sources.append("gg")
        weekly |= set(gg.weekly_closed)
    if sn_entry and any(v is not None for v in sn_lh.values()):
        sources.append("snlib")
    weekly |= set((sn_entry or {}).get("rooms_closed_weekdays") or [])
    gg_slots = {"weekday": gg.weekday, "sat": gg.weekend, "sun": gg.weekend,
                "holiday": "closed" if gg.holiday_closed else None} if gg else {}
    for k in slots:
        val, why = merge_slot(gg_slots.get(k), sn_lh.get(k))
        slots[k] = val
        if why:
            conflicts.append(f"{k}: {why}")
    return {
        "loan_hours": slots,
        "rooms_closed_weekdays": sorted(weekly, key=WEEKDAY_CHARS.index),
        "sources": sources,
        "conflicts": conflicts,
        "gg_note": gg.note if gg else None,
        "snlib_note": (sn_entry or {}).get("loan_hours_note"),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="자료실 시간 합치기 (경기데이터드림 + snlib)")
    ap.add_argument("--month", default="2026-12")
    ap.add_argument("--sigun", default="성남시")
    args = ap.parse_args(argv)
    month = int(args.month.split("-")[1])

    std = json.loads(STD.read_text(encoding="utf-8"))
    by_name = {r["std_name"]: r for r in std if r["std_type"] == "공공도서관"}
    try:
        gg_rows = fetch_libraries(args.sigun)
    except GGError as e:
        print(f"경기데이터드림 실패 — snlib 값만 씁니다: {e}")
        gg_rows = []
    gg_by_id = {by_name[r["LIBRRY_NM"]]["id"]: r for r in gg_rows if r.get("LIBRRY_NM") in by_name}
    sn = {e["library_id"]: e for e in (yaml.safe_load(SNLIB_YAML.read_text(encoding="utf-8")) or {})["libraries"]}

    from datetime import datetime

    libs = {}
    for lid in sorted(set(gg_by_id) | set(sn)):
        libs[lid] = merge(gg_by_id.get(lid), sn.get(lid), month)
    payload = {"month": args.month, "checked_at": datetime.now(KST).date().isoformat(),
               "sources": {"gg": "경기데이터드림 TBGGIBLLBR (경기도 공공도서관 현황)",
                           "snlib": "성남시도서관 홈페이지 이용시간·휴관일"},
               "libraries": libs}
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8",
                   newline="\n")

    names = {r["id"]: r["std_name"] for r in std}
    lines = [f"# 자료실(대출) 시간 — {args.month} (확인일 {payload['checked_at']})", "",
             "경기데이터드림 공공도서관 현황 API와 도서관 홈페이지 이용시간 페이지를 합친 결과. "
             "시간이 다르면 더 좁은 쪽을 쓴다.", "",
             "| 도서관 | 출처 | 평일 | 토 | 일 | 공휴일 | 매주 휴실 | 충돌 |", "|---|---|---|---|---|---|---|---|"]
    for lid, v in libs.items():
        lh = v["loan_hours"]
        lines.append(f"| {names.get(lid, lid)} | {'+'.join(v['sources']) or '-'} | {lh['weekday'] or '?'} | "
                     f"{lh['sat'] or '?'} | {lh['sun'] or '?'} | {lh['holiday'] or '?'} | "
                     f"{'·'.join(v['rooms_closed_weekdays']) or '-'} | {'; '.join(v['conflicts']) or '-'} |")
    skipped = sorted(r["LIBRRY_NM"] for r in gg_rows if r.get("LIBRRY_NM") not in by_name)
    if skipped:
        lines += ["", f"경기 API에만 있고 표준데이터 공공도서관이 아닌 곳(제외): {', '.join(skipped)}"]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines[4:]))
    print(f"→ {OUT.relative_to(ROOT)}, {REPORT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
