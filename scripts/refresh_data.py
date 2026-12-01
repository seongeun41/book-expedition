"""제출 후 데이터만 갱신한다 (decisions.md D25 — 코드는 고치지 않는다). 하루 1회 실행.

- 성남시도서관 달력·휴관 공지·이용시간(snlib, D22) + 경기데이터드림 자료실 시간(D23) → 대장 검증(V1~V7)
  → data/processed/closures/{YYYY-MM}.json, data/processed/library_hours.json, sources/snlib.yaml
- 정보나루 소장·대출 여부는 여기서 다루지 않는다: 요청 때 하루 캐시로 자동 갱신된다.
- 실패하면 이전 파일을 그대로 둔다 (검증을 통과하지 못한 대장은 JSON을 쓰지 않음).

사용: .venv/Scripts/python scripts/refresh_data.py [--month YYYY-MM]
"""
from __future__ import annotations

import argparse
import pathlib
import sys
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")

from bookexp.models import KST  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="데이터 갱신 (휴관·자료실 시간)")
    ap.add_argument("--month", default=datetime.now(KST).strftime("%Y-%m"))
    args = ap.parse_args(argv)
    import crawl_snlib

    print(f"[{datetime.now(KST):%Y-%m-%d %H:%M}] 데이터 갱신 {args.month}")
    code = crawl_snlib.main(["--month", args.month])
    print("완료" if code == 0 else f"실패(종료 코드 {code}) — 이전 데이터 유지")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
