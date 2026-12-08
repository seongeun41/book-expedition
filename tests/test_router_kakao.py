"""이동 수단 4종 추정과 카카오모빌리티 자동차 길찾기 (D27). 네트워크 없음 (httpx MockTransport)."""
import json
import math
from datetime import datetime

import httpx
import pytest

from bookexp.models import KST
from bookexp.router import (
    KAKAO_DIRECTIONS,
    KAKAO_FUTURE,
    KakaoCarRouter,
    Leg,
    StraightLineRouter,
    estimate_minutes,
    haversine_km,
    make_router,
)

A = (37.3948, 127.1112)  # 판교역 부근
B = (37.3784, 127.1130)  # 약 1.8 km 남쪽
NOW = datetime(2026, 12, 2, 9, 0, tzinfo=KST)
DEPART = datetime(2026, 12, 18, 10, 0, tzinfo=KST)
KEY = "test-kakao-key-1234"


def path_km(a, b):
    return haversine_km(a, b) * 1.3


def test_estimates_for_all_modes():
    km = path_km(A, B)
    r = StraightLineRouter()
    for mode in ("walk", "bike", "transit", "car"):
        leg = r.leg(A, B, [mode])
        assert leg == Leg(mode=mode, minutes=estimate_minutes(km, mode), distance_km=round(km, 2))
    assert estimate_minutes(km, "bike") == math.ceil(2 + km / 13 * 60)
    assert estimate_minutes(km, "car") == math.ceil(3 + km / 25 * 60)
    # 여러 수단을 허용하면 구간마다 가장 빠른 것
    assert r.leg(A, B, ["walk", "bike", "transit", "car"]).mode == "car"
    assert r.leg(A, B, ["walk", "bike"]).mode == "bike"


def _router(tmp_path, handler, **kw):
    calls = []

    def wrapped(request):
        calls.append(request)
        return handler(request)

    r = KakaoCarRouter(KEY, cache_dir=tmp_path, clock=lambda: NOW, transport=httpx.MockTransport(wrapped), **kw)
    return r, calls


def ok(duration_s=754, distance_m=2310):
    return lambda request: httpx.Response(200, json={"routes": [{"result_code": 0, "result_msg": "길찾기 성공",
                                                                 "summary": {"duration": duration_s,
                                                                             "distance": distance_m}}]})


def test_future_departure_uses_future_api_and_caches(tmp_path):
    r, calls = _router(tmp_path, ok())
    leg = r.leg(A, B, ["car"], DEPART)
    assert leg == Leg(mode="car", minutes=13, distance_km=2.31, source="kakao")  # 754초 → 13분 올림
    req = calls[0]
    assert str(req.url).startswith(KAKAO_FUTURE)
    assert req.url.params["departure_time"] == "202612181000"
    assert req.url.params["origin"] == f"{A[1]},{A[0]}"  # 경도,위도
    assert req.headers["Authorization"] == f"KakaoAK {KEY}"
    # 같은 날 같은 구간은 캐시 (호출 0건)
    assert r.leg(A, B, ["car"], DEPART) == leg and len(calls) == 1
    assert r.calls_today() == 1
    assert KEY not in "".join(p.read_text(encoding="utf-8") for p in tmp_path.rglob("*.json"))


def test_departure_now_uses_realtime_api(tmp_path):
    r, calls = _router(tmp_path, ok())
    r.leg(A, B, ["car"], NOW)
    assert str(calls[0].url).startswith(KAKAO_DIRECTIONS) and "departure_time" not in calls[0].url.params


def test_other_modes_never_call_kakao(tmp_path):
    r, calls = _router(tmp_path, ok())
    leg = r.leg(A, B, ["walk", "transit"], DEPART)
    assert leg.source == "estimate" and leg.mode in ("walk", "transit") and calls == []


def test_kakao_time_competes_with_other_modes(tmp_path):
    r, _ = _router(tmp_path, ok(duration_s=60 * 60))  # 막혀서 60분이면 대중교통 추정이 이긴다
    leg = r.leg(A, B, ["transit", "car"], DEPART)
    assert leg.mode == "transit" and leg.source == "estimate"


@pytest.mark.parametrize("handler", [
    lambda request: httpx.Response(401, json={"msg": "unauthorized"}),
    lambda request: httpx.Response(200, json={"routes": [{"result_code": 104, "result_msg": "너무 가까움"}]}),
    lambda request: (_ for _ in ()).throw(httpx.ConnectError("down")),
])
def test_failure_falls_back_to_estimate_and_is_not_cached(tmp_path, handler, caplog):
    r, calls = _router(tmp_path, handler)
    leg = r.leg(A, B, ["car"], DEPART)
    assert leg == StraightLineRouter().leg(A, B, ["car"]) and leg.source == "estimate"
    r.leg(A, B, ["car"], DEPART)
    assert len(calls) == 2  # 실패는 캐시하지 않는다
    assert KEY not in caplog.text


def test_daily_limit_falls_back_without_calling(tmp_path):
    r, calls = _router(tmp_path, ok(), daily_limit=1)
    r.leg(A, B, ["car"], DEPART)
    leg = r.leg(B, A, ["car"], DEPART)
    assert leg.source == "estimate" and len(calls) == 1


def test_make_router_needs_live_and_key(monkeypatch):
    monkeypatch.setenv("KAKAO_REST_API_KEY", KEY)
    assert isinstance(make_router("fixture"), StraightLineRouter)  # 목업은 항상 추정 (테스트 고정)
    assert isinstance(make_router("live"), KakaoCarRouter)
    monkeypatch.setenv("KAKAO_REST_API_KEY", " ")
    assert isinstance(make_router("live"), StraightLineRouter)


def test_walk_preferred_up_to_20_minutes():
    from bookexp.router import WALK_PREFER_MAX_MIN

    r = StraightLineRouter()
    # 도보 20분 이하 → 대중교통이 더 빨라도 도보
    near = (A[0] - 0.0100, A[1])  # 약 1.1km → 경로 1.45km → 도보 20분
    leg = r.leg(A, near, ["walk", "transit"])
    assert leg.mode == "walk" and leg.minutes <= WALK_PREFER_MAX_MIN
    far = (A[0] - 0.0115, A[1])  # 도보 21분 이상 → 가장 빠른 것
    leg = r.leg(A, far, ["walk", "transit"])
    walk = r.leg(A, far, ["walk"]).minutes
    assert walk > WALK_PREFER_MAX_MIN and leg.mode == "transit"
    assert r.leg(A, near, ["car"]).mode == "car"  # 도보를 고르지 않으면 영향 없음
