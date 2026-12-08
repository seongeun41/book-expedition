"""제출 후 데이터만 갱신한다 (decisions.md D25 — 코드는 고치지 않는다). 하루 1회 실행.

공공데이터만 쓴다 (D26):
- 경기데이터드림 공공도서관 현황(자료실 시간·휴관일) + 경기 API에 없는 도서관은 정보나루 자료실 시간
  → data/processed/library_hours.json (scripts/build_hours.py)
- 정기 휴관 규칙은 전국도서관표준데이터(library_master.json)에 있다 — 표준데이터가 바뀌면
  fetch_std_libraries.py → build_std_gyeonggi.py → build_master.py --mode live → build_hours.py 순서로 다시.
- 정보나루 소장·대출 여부는 여기서 다루지 않는다: 요청 때 하루 캐시로 자동 갱신된다.
- 실패하면 이전 파일을 그대로 둔다.
- 도서관 홈페이지(snlib)는 수집하지 않는다 (약관, D26).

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
    ap = argparse.ArgumentParser(description="데이터 갱신 (자료실 시간·휴관일, 공공데이터)")
    ap.add_argument("--month", default=datetime.now(KST).strftime("%Y-%m"))
    args = ap.parse_args(argv)
    import build_hours

    print(f"[{datetime.now(KST):%Y-%m-%d %H:%M}] 데이터 갱신 {args.month}")
    code = build_hours.main(["--month", args.month])
    print("완료" if code == 0 else f"실패(종료 코드 {code}) — 이전 데이터 유지")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
