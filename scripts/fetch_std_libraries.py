"""전국도서관표준데이터(data.go.kr/data/15013109) 전체를 내려받아 data/raw/에 저장한다 (T02).

포털의 'CSV 다운로드' 버튼은 브라우저에서 아래 두 JSON을 받아 CSV를 만든다. 같은 요청을 그대로 재현한다.
  1) /download/columList.json?pk=15013109&ext=CSV   → 열 목록, 전체 건수
  2) /download/standard.json?publicDataPk=15013109  → 행 데이터 (페이지당 10,000건)
인증키가 필요 없다. robots.txt는 /download/를 막지 않는다. 요청 사이에 1초 이상 쉰다.

산출물:
  data/raw/std_libraries.json  (응답 원본: 열 정보 + 행)
  data/raw/std_libraries.csv   (UTF-8, 한국어 열 이름 — 포털 CSV와 같은 열 순서)
사용: .venv/Scripts/python scripts/fetch_std_libraries.py
"""
import csv
import json
import pathlib
import sys
import time
import urllib.parse
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
BASE = "https://www.data.go.kr"
PK = "15013109"
UA = "book-expedition/0.1 (contest prototype)"
PER_PAGE = 10000


def get_json(path: str, params: list[tuple[str, str]]) -> dict:
    url = BASE + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def main() -> None:
    header = get_json("/download/columList.json", [("pk", PK), ("ext", "CSV")])
    cols = header["columList"]
    table = header["tableVO"]
    total = int(header["totalCount"])
    pages = -(-total // PER_PAGE)
    rows: list[dict] = []
    for page in range(1, pages + 1):
        time.sleep(1.0)
        params = [("publicDataPk", PK)]
        params += [("colNmList", c) for c in table["colNmList"]]
        params += [
            ("totalCount", str(total)),
            ("svcTableNm", table["svcTableNm"]),
            ("perPage", str(PER_PAGE)),
            ("page", str(page)),
        ]
        data = get_json("/download/standard.json", params)
        rows.extend(data)
    if len(rows) != total:
        raise SystemExit(f"행 수 불일치: 받은 {len(rows)} / 전체 {total}")

    RAW.mkdir(parents=True, exist_ok=True)
    (RAW / "std_libraries.json").write_text(
        json.dumps({"columns": cols, "totalCount": total, "rows": rows}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    with (RAW / "std_libraries.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow([c["columNm"] for c in cols])
        for row in rows:
            w.writerow([("" if row.get(c["columCode"]) is None else row.get(c["columCode"])) for c in cols])
    print(f"저장: {total}행, 열 {len(cols)}개 → data/raw/std_libraries.csv, std_libraries.json")


if __name__ == "__main__":
    main()
