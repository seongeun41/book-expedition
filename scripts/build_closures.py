"""운영자 확인 휴관 대장을 검증하고 런타임용 JSON으로 바꾼다 (T14′, decisions.md D19·D20).

사용:
  .venv/Scripts/python scripts/build_closures.py            # data/manual/closures/2026-12.yaml
  .venv/Scripts/python scripts/build_closures.py --month 2026-12 --strict   # 제출용 (필수 4곳 2차 대조까지)

산출물 (검증을 하나라도 통과하지 못하면 아무것도 쓰지 않는다):
  data/processed/closures/{month}.json        런타임이 읽는 {coverage, events}. 손으로 고치지 않는다
  data/processed/closures/{month}_review.md   되읽기 표 (2차 대조 때 홈페이지 화면과 맞춰 본다)
네트워크를 쓰지 않는다. snlib.go.kr에 요청하지 않는다.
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

from bookexp.closures.ledger import LedgerError, build  # noqa: E402
from bookexp.models import Library  # noqa: E402

STD = ROOT / "data" / "processed" / "std_seongnam.json"
MANUAL = ROOT / "data" / "manual" / "closures"
OUT = ROOT / "data" / "processed" / "closures"


def target_libraries() -> list[Library]:
    """대상: 표준데이터의 공공도서관 중 snlib 계열 (library_master.json(T03) 없이도 돈다)."""
    rows = json.loads(STD.read_text(encoding="utf-8"))
    return [Library.model_validate(r) for r in rows if r["std_type"] == "공공도서관" and r["site_family"] == "snlib"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="운영자 확인 휴관 대장 검증·변환")
    ap.add_argument("--month", default="2026-12")
    ap.add_argument("--input", type=pathlib.Path)
    ap.add_argument("--out-dir", type=pathlib.Path, default=OUT)
    ap.add_argument("--strict", action="store_true", help="제출용: 필수 4곳 confirmed + 달력 대조 + 2차 대조")
    args = ap.parse_args(argv)

    src = args.input or (MANUAL / f"{args.month}.yaml")
    if not src.exists():
        print(f"대장 파일이 없습니다: {src}")
        return 2
    ledger = yaml.safe_load(src.read_text(encoding="utf-8")) or {}
    if str(ledger.get("month")) != args.month:
        print(f"대장의 month({ledger.get('month')!r})가 --month({args.month})와 다릅니다")
        return 2
    try:
        result = build(ledger, target_libraries(), strict=args.strict)
    except LedgerError as e:
        print(f"검증 실패 ({len(e.errors)}건). JSON을 쓰지 않았습니다.")
        for msg in e.errors:
            print(f"  - {msg}")
        return 1

    args.out_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.out_dir / f"{args.month}.json"
    review_path = args.out_dir / f"{args.month}_review.md"
    json_path.write_text(result.to_json(), encoding="utf-8", newline="\n")
    review_path.write_text(result.review_md, encoding="utf-8", newline="\n")
    print(f"검증 통과: 도서관 {len(result.coverage)}곳, 이벤트 {len(result.events)}건")
    for w in result.warnings:
        print(f"  경고: {w}")
    print(f"→ {json_path.relative_to(ROOT) if json_path.is_relative_to(ROOT) else json_path}")
    print(f"→ {review_path.relative_to(ROOT) if review_path.is_relative_to(ROOT) else review_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
