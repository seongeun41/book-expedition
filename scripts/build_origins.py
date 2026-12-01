"""프리셋 출발지 좌표를 카카오 로컬 API로 한 번 받아 data/origins.json에 저장한다 (decisions.md D12).

좌표는 추측하지 않는다. 프리셋 이름이 들어오면 런타임은 이 파일만 본다 (심사 재실행 일관성).
사용: .venv/Scripts/python scripts/build_origins.py      (.env의 KAKAO_REST_API_KEY 필요)
"""
from __future__ import annotations

import json
import pathlib
import ssl
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8")

import httpx  # noqa: E402

from bookexp.config import get_setting, mask  # noqa: E402

OUT = ROOT / "data" / "origins.json"
KEYWORD_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"
ADDRESS_URL = "https://dapi.kakao.com/v2/local/search/address.json"

# 이름: (검색어, 주소 검색어 또는 None, 고를 때 기대하는 카테고리 일부)
PRESETS = {
    "판교아지트": ("카카오 판교아지트", "경기 성남시 분당구 판교역로 166", None),
    "판교역": ("판교역 신분당선", None, "지하철"),
    "정자역": ("정자역 신분당선", None, "지하철"),
    "서현역": ("서현역 수인분당선", None, "지하철"),
    "수내역": ("수내역 수인분당선", None, "지하철"),
    "야탑역": ("야탑역 수인분당선", None, "지하철"),
}


def search(client: httpx.Client, url: str, query: str) -> list[dict]:
    r = client.get(url, params={"query": query, "size": 5})
    r.raise_for_status()
    return r.json().get("documents", [])


def resolve(client: httpx.Client, name: str, keyword: str, address: str | None, category: str | None) -> dict:
    docs = search(client, KEYWORD_URL, keyword)
    if category:
        docs = [d for d in docs if category in (d.get("category_name") or "")] or docs
    if docs:
        d = docs[0]
        return {"lat": round(float(d["y"]), 7), "lng": round(float(d["x"]), 7), "matched_name": d.get("place_name"),
                "address": d.get("road_address_name") or d.get("address_name"), "source": "kakao_keyword",
                "query": keyword}
    if address:
        time.sleep(0.5)
        docs = search(client, ADDRESS_URL, address)
        if docs:
            d = docs[0]
            return {"lat": round(float(d["y"]), 7), "lng": round(float(d["x"]), 7), "matched_name": address,
                    "address": d.get("address_name"), "source": "kakao_address", "query": address}
    raise RuntimeError(f"카카오에서 '{name}'을(를) 찾지 못함")


def main(argv: list[str] | None = None, transport: httpx.BaseTransport | None = None, out: pathlib.Path = OUT) -> int:
    key = get_setting("KAKAO_REST_API_KEY")
    if not key:
        print("KAKAO_REST_API_KEY가 비어 있습니다 (.env). 카카오 디벨로퍼스 > 내 애플리케이션 > 앱 키 > REST API 키")
        return 2
    origins = {}
    with httpx.Client(headers={"Authorization": f"KakaoAK {key}"}, timeout=20,
                      verify=ssl.create_default_context(), transport=transport) as client:
        for name, (keyword, address, category) in PRESETS.items():
            try:
                origins[name] = resolve(client, name, keyword, address, category)
            except (httpx.HTTPError, RuntimeError, ValueError, KeyError) as e:
                print(mask(f"실패: {name}: {e!r}", [key]))
                return 1
            print(f"{name}: {origins[name]['lat']}, {origins[name]['lng']} ({origins[name]['matched_name']})")
            time.sleep(0.5)
    payload = {"_note": "카카오 로컬 API로 받은 프리셋 출발지 좌표 (D12). 다시 받으려면 scripts/build_origins.py",
               "origins": origins}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
