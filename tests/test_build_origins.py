"""scripts/build_origins.py: 카카오 로컬 API 응답 → data/origins.json (네트워크 없음)."""
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_origins  # noqa: E402


def test_builds_origins_with_category_filter(tmp_path, monkeypatch):
    monkeypatch.setenv("KAKAO_REST_API_KEY", "FAKE-KAKAO-KEY")
    monkeypatch.setattr(build_origins.time, "sleep", lambda s: None)

    def handler(request):
        assert request.headers["Authorization"] == "KakaoAK FAKE-KAKAO-KEY"
        q = request.url.params["query"]
        if "아지트" in q:
            return httpx.Response(200, json={"documents": []})  # 키워드로 못 찾으면 주소 검색
        if request.url.path.endswith("address.json"):
            return httpx.Response(200, json={"documents": [{"x": "127.1109", "y": "37.3952", "address_name": "판교역로 166"}]})
        return httpx.Response(200, json={"documents": [
            {"x": "127.0", "y": "37.0", "place_name": f"{q} 버스정류장", "category_name": "교통,수송 > 버스정류장"},
            {"x": "127.1111", "y": "37.3948", "place_name": q, "category_name": "교통,수송 > 지하철,전철 > 신분당선"},
        ]})

    out = tmp_path / "origins.json"
    assert build_origins.main([], transport=httpx.MockTransport(handler), out=out) == 0
    data = json.loads(out.read_text(encoding="utf-8"))["origins"]
    assert set(data) == set(build_origins.PRESETS)
    assert data["판교아지트"]["source"] == "kakao_address" and data["판교아지트"]["lat"] == 37.3952
    assert data["판교역"]["lat"] == 37.3948  # 버스정류장이 아니라 지하철역을 고름
    assert "FAKE-KAKAO-KEY" not in out.read_text(encoding="utf-8")


def test_missing_key(monkeypatch, tmp_path):
    monkeypatch.setattr(build_origins, "get_setting", lambda name, default="": "")
    assert build_origins.main([], out=tmp_path / "o.json") == 2
