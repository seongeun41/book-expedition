"""전국도서관표준데이터(CSV)에서 경기도 공공도서관만 골라 Library 목록을 만든다 (서비스 범위: 경기도, 2026-12-08).

입력:  data/raw/std_libraries.csv (UTF-8, scripts/fetch_std_libraries.py)
출력:  data/processed/std_gyeonggi.json
       data/processed/std_gyeonggi_closed_strings.txt  (고유 휴관일 문자열과 해석 결과)

- 도서관유형이 '공공도서관'인 행만 (작은도서관·어린이도서관·전문도서관 제외). 같은 (이름, 주소)가 여러 행이면 하나만 (pick_rows).
- id: 성남시는 예전과 같다 (snlib 경로가 있으면 sn-{경로}, 없으면 sn-{sha1(이름|주소) 앞 8자}).
  다른 시군은 gg-{sha1(이름|주소) 앞 8자}. 같은 입력이면 같은 id.
- 필드 모양은 성남 전용이던 std_seongnam.json(scripts/build_std_seongnam.py)과 같다.

표준 라이브러리만 쓴다. 다시 돌려도 같은 결과가 나온다.
실행: .venv/Scripts/python scripts/build_std_gyeonggi.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from bookexp.closures.rules import parse_rule  # noqa: E402
from build_std_seongnam import HOURS_COLS, SNLIB_PATHS, format_hours, snlib_path, to_float, to_int  # noqa: E402

RAW_CSV = ROOT / "data" / "raw" / "std_libraries.csv"
OUT_JSON = ROOT / "data" / "processed" / "std_gyeonggi.json"
OUT_CLOSED = ROOT / "data" / "processed" / "std_gyeonggi_closed_strings.txt"

SIDO = "경기도"
TYPE_KEEP = "공공도서관"


def make_id(sigungu: str, name: str, address: str, path: str | None) -> str:
    if sigungu.startswith("성남"):
        if path is not None and path in SNLIB_PATHS:
            return f"sn-{path}"
        prefix = "sn"
    else:
        prefix = "gg"
    digest = hashlib.sha1(f"{name}|{address}".encode("utf-8")).hexdigest()
    return f"{prefix}-{digest[:8]}"


def _open_minutes(r: dict) -> int:
    total = 0
    for s_col, e_col in HOURS_COLS.values():
        s_val, e_val = (r.get(s_col) or "").strip(), (r.get(e_col) or "").strip()
        if len(s_val) == 5 and len(e_val) == 5:
            total += max(0, int(e_val[:2]) * 60 + int(e_val[3:]) - int(s_val[:2]) * 60 - int(s_val[3:]))
    return total


def pick_rows(rows: list[dict]) -> tuple[list[dict], list[str]]:
    """경기 공공도서관 행. 같은 (이름, 주소)가 여러 행이면 하나만: 이름에 '자료실'이 있는 것(대출하는 곳),
    데이터기준일자가 늦은 것, 운영시간 합이 짧은 것(헛걸음 방지), 원본 순서가 앞선 것 순으로.
    이름 끝의 '(자료실)'·'(열람실)'은 떼고 비교한다. (원본 2026-12: 상현도서관 2행 — 공휴일 시간만 다름,
    의왕 중앙도서관(자료실)·(열람실))"""
    groups: dict[tuple[str, str], list[tuple[int, dict]]] = {}
    for i, r in enumerate(rows):
        if (r.get("시도명") or "").strip() != SIDO or (r.get("도서관유형") or "").strip() != TYPE_KEEP:
            continue
        name = re.sub(r"\((?:자료실|열람실)\)$", "", (r.get("도서관명") or "").strip())
        key = (name, (r.get("소재지도로명주소") or "").strip())
        groups.setdefault(key, []).append((i, r))
    kept, dropped = [], []
    for key, items in groups.items():
        items.sort(key=lambda t: ("자료실" not in (t[1].get("도서관명") or ""),
                                  -int((t[1].get("데이터기준일자") or "0").replace("-", "") or 0),
                                  _open_minutes(t[1]), t[0]))
        kept.append(items[0])
        dropped += [f"{key[0]} ({key[1]})" for _ in items[1:]]
    kept.sort(key=lambda t: t[0])
    return [r for _, r in kept], dropped


def build_rows(rows: list[dict]) -> list[dict]:
    """경기 공공도서관 행 → Library dict 목록 (id순)."""
    zero: Counter = Counter()
    out = []
    for r in pick_rows(rows)[0]:
        sigungu = (r.get("시군구명") or "").strip()
        name = (r.get("도서관명") or "").strip()
        address = (r.get("소재지도로명주소") or "").strip()
        homepage = (r.get("홈페이지주소") or "").strip()
        path = snlib_path(homepage)
        hours_raw, hours = {}, {}
        for key, (s_col, e_col) in HOURS_COLS.items():
            s_val = (r.get(s_col) or "").strip()
            e_val = (r.get(e_col) or "").strip()
            hours_raw[key] = {"start": s_val, "end": e_val}
            hours[key] = format_hours(s_val, e_val, zero, key)
        hours["sun"] = None
        out.append({
            "id": make_id(sigungu, name, address, path),
            "d4l_code": None,
            "std_name": name,
            "std_type": TYPE_KEEP,
            "region": f"{SIDO} {sigungu}",
            "address": address,
            "operator": (r.get("운영기관명") or "").strip(),
            "lat": to_float(r.get("위도", "")),
            "lng": to_float(r.get("경도", "")),
            "homepage": homepage,
            "phone": (r.get("도서관전화번호") or "").strip(),
            "site_family": "snlib" if path is not None else None,
            "site_path": path,
            "loan_limit": to_int(r.get("대출가능권수", "")),
            "loan_days": to_int(r.get("대출가능일수", "")),
            "hours": hours,
            "hours_raw": hours_raw,
            "regular_rule": (r.get("휴관일") or "").strip(),
            "rooms": {},
            "std_as_of": (r.get("데이터기준일자") or "").strip(),
        })
    out.sort(key=lambda x: x["id"])
    ids = [x["id"] for x in out]
    if len(ids) != len(set(ids)):
        dup = sorted({i for i in ids if ids.count(i) > 1})
        raise SystemExit(f"중복 id: {dup}")
    return out


def closed_lines(libraries: list[dict]) -> list[str]:
    counts = Counter(x["regular_rule"] for x in libraries)
    unknown = [s for s in counts if parse_rule(s).unknown]
    lines = [f"# 경기도 공공도서관 {len(libraries)}행, 고유 휴관일 문자열 {len(counts)}개, "
             f"해석 못 한 조각이 있는 문자열 {len(unknown)}개 ({sum(counts[s] for s in unknown)}행)",
             "# 형식: 행 수 | 원문 | 해석 못 한 조각 (없으면 -)"]
    for s in sorted(counts):
        unk = parse_rule(s).unknown
        lines.append(f"{counts[s]} | {s} | {', '.join(unk) if unk else '-'}")
    return lines


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    with RAW_CSV.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    libraries = build_rows(rows)
    for d in pick_rows(rows)[1]:
        print(f"같은 도서관 중복 행 하나 뺌: {d}")
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    with OUT_JSON.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(libraries, f, ensure_ascii=False, indent=2)
        f.write("\n")
    lines = closed_lines(libraries)
    OUT_CLOSED.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    by_city = Counter(x["region"] for x in libraries)
    print(f"경기도 공공도서관 {len(libraries)}행 ({len(by_city)}개 시군) → {OUT_JSON.relative_to(ROOT)}")
    print(lines[0][2:])
    no_xy = [x["id"] for x in libraries if x["lat"] is None or x["lng"] is None]
    print(f"좌표 없음 {len(no_xy)}행")


if __name__ == "__main__":
    main()
