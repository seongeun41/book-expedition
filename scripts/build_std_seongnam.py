"""전국도서관표준데이터(CSV)에서 성남시 도서관만 골라 Library 목록을 만든다.

입력:  data/raw/std_libraries.csv (UTF-8)
출력:  data/processed/std_seongnam.json
       data/processed/std_seongnam_closed_strings.txt

서비스 범위는 2026-12-08부터 경기도 전체다 (scripts/build_std_gyeonggi.py → std_gyeonggi.json). 이 파일은
성남 홈페이지 관련 도구(build_closures·snlib 테스트)와 목업(make_mock_fixtures, build_master --mode fixture)용으로 남긴다.

표준 라이브러리만 쓴다. 다시 돌려도 같은 결과가 나온다.
실행: .venv/Scripts/python scripts/build_std_seongnam.py
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
RAW_CSV = ROOT / "data" / "raw" / "std_libraries.csv"
OUT_JSON = ROOT / "data" / "processed" / "std_seongnam.json"
OUT_CLOSED = ROOT / "data" / "processed" / "std_seongnam_closed_strings.txt"

SIDO = "경기도"
SIGUNGU_PREFIX = "성남"
TYPES_KEEP = ("공공도서관", "작은도서관")

# HANDOFF 2.2의 snlib 경로 목록 (small 제외)
SNLIB_PATHS = {
    "pg", "cpg", "uj", "bd", "sh", "sn", "gm", "ct", "hor", "mjg", "bj",
    "wr", "gd", "ng", "jw", "cjw", "sj", "bt",
}

HOURS_COLS = {
    "weekday": ("평일운영시작시각", "평일운영종료시각"),
    "sat": ("토요일운영시작시각", "토요일운영종료시각"),
    "holiday": ("공휴일운영시작시각", "공휴일운영종료시각"),
}


def to_int(value: str) -> int | None:
    value = (value or "").strip()
    try:
        return int(value)
    except ValueError:
        return None


def to_float(value: str) -> float | None:
    value = (value or "").strip()
    try:
        return float(value)
    except ValueError:
        return None


def format_hours(start: str, end: str, counter: Counter, label: str) -> str | None:
    """'HH:MM-HH:MM' / 'closed' / None. 00:00~00:00은 휴관(closed)."""
    start = (start or "").strip()
    end = (end or "").strip()
    if not start or not end:
        return None
    if start == "00:00" and end == "00:00":
        counter[label] += 1
        return "closed"
    return f"{start}-{end}"


def snlib_path(homepage: str) -> str | None:
    """홈페이지가 snlib.go.kr이면 첫 경로 세그먼트를 돌려준다."""
    try:
        parsed = urlparse((homepage or "").strip())
    except ValueError:
        return None
    host = parsed.netloc.lower()
    if host not in ("snlib.go.kr", "www.snlib.go.kr"):
        return None
    segments = [s for s in parsed.path.split("/") if s]
    return segments[0] if segments else None


def make_id(name: str, address: str, path: str | None) -> str:
    if path is not None and path in SNLIB_PATHS:
        return f"sn-{path}"
    digest = hashlib.sha1(f"{name}|{address}".encode("utf-8")).hexdigest()
    return f"sn-{digest[:8]}"


def main() -> None:
    with RAW_CSV.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    total_rows = len(rows)
    sido_rows = [r for r in rows if (r.get("시도명") or "").strip() == SIDO]
    sn_rows = [
        r for r in sido_rows
        if (r.get("시군구명") or "").strip().startswith(SIGUNGU_PREFIX)
    ]
    type_counts_all_sn = Counter((r.get("도서관유형") or "").strip() for r in sn_rows)
    kept = [r for r in sn_rows if (r.get("도서관유형") or "").strip() in TYPES_KEEP]
    other_types = {
        k: v for k, v in type_counts_all_sn.items() if k not in TYPES_KEEP
    }

    zero_counter: Counter = Counter()
    libraries = []
    closed_strings: set[str] = set()
    for r in kept:
        name = (r.get("도서관명") or "").strip()
        address = (r.get("소재지도로명주소") or "").strip()
        homepage = (r.get("홈페이지주소") or "").strip()
        path = snlib_path(homepage)
        is_snlib = path is not None

        hours_raw = {}
        hours = {}
        for key, (s_col, e_col) in HOURS_COLS.items():
            s_val = (r.get(s_col) or "").strip()
            e_val = (r.get(e_col) or "").strip()
            hours_raw[key] = {"start": s_val, "end": e_val}
            hours[key] = format_hours(s_val, e_val, zero_counter, f"{key}")
        hours["sun"] = None

        regular_rule = (r.get("휴관일") or "").strip()
        if regular_rule:
            closed_strings.add(regular_rule)

        libraries.append({
            "id": make_id(name, address, path),
            "d4l_code": None,
            "std_name": name,
            "std_type": (r.get("도서관유형") or "").strip(),
            "region": f"{SIDO} {SIGUNGU_PREFIX}시",
            "address": address,
            "operator": (r.get("운영기관명") or "").strip(),
            "lat": to_float(r.get("위도", "")),
            "lng": to_float(r.get("경도", "")),
            "homepage": homepage,
            "phone": (r.get("도서관전화번호") or "").strip(),
            "site_family": "snlib" if is_snlib else None,
            "site_path": path,
            "loan_limit": to_int(r.get("대출가능권수", "")),
            "loan_days": to_int(r.get("대출가능일수", "")),
            "hours": hours,
            "hours_raw": hours_raw,
            "regular_rule": regular_rule,
            "rooms": {},
            "std_as_of": (r.get("데이터기준일자") or "").strip(),
        })

    libraries.sort(key=lambda x: x["id"])
    ids = [x["id"] for x in libraries]
    dup_ids = sorted({i for i in ids if ids.count(i) > 1})

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    with OUT_JSON.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(libraries, f, ensure_ascii=False, indent=2)
        f.write("\n")

    closed_sorted = sorted(closed_strings)
    with OUT_CLOSED.open("w", encoding="utf-8", newline="\n") as f:
        f.write(f"# 성남 행 수: {len(libraries)}, 고유 휴관일 문자열 수: {len(closed_sorted)}\n")
        for s in closed_sorted:
            f.write(s + "\n")

    # 콘솔 요약은 ASCII만 출력한다 (한국어 라벨은 키로만 쓴다).
    print("total_rows", total_rows)
    print("sido_rows", len(sido_rows))
    print("seongnam_rows_all_types", len(sn_rows))
    print("kept_rows", len(libraries))
    print("kept_type_counts", {ascii(k): sum(1 for x in libraries if x["std_type"] == k) for k in TYPES_KEEP})
    print("other_types_in_seongnam", {ascii(k): v for k, v in other_types.items()})
    print("std_as_of_counts", dict(Counter(x["std_as_of"] for x in libraries)))
    print("zero_hours_counts", dict(zero_counter))
    print("closed_unique_strings", len(closed_sorted))
    print("duplicate_ids", dup_ids)
    print("id_unique", len(set(ids)) == len(ids))


if __name__ == "__main__":
    main()
