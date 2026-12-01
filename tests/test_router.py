import math

import pytest

from bookexp.router import (
    EARTH_RADIUS_KM,
    Leg,
    Router,
    StraightLineRouter,
    haversine_km,
)

# 위도 1도(자오선)의 길이 = R * pi / 180
ONE_DEG_LAT_KM = EARTH_RADIUS_KM * math.radians(1)
ORIGIN = (0.0, 0.0)
ONE_DEG_NORTH = (1.0, 0.0)


def _point_north_of_origin(straight_km: float) -> tuple[float, float]:
    """원점에서 자오선 방향으로 주어진 직선거리만큼 떨어진 지점."""
    return (math.degrees(straight_km / EARTH_RADIUS_KM), 0.0)


def test_haversine_one_degree_latitude():
    assert haversine_km(ORIGIN, ONE_DEG_NORTH) == pytest.approx(ONE_DEG_LAT_KM, abs=1e-9)
    assert ONE_DEG_LAT_KM == pytest.approx(111.195, abs=0.001)


def test_haversine_seoul_city_hall_to_busan_city_hall():
    # 서울시청(37.5665, 126.9780) ~ 부산시청(35.1796, 129.0756): 직선 약 325 km
    d = haversine_km((37.5665, 126.9780), (35.1796, 129.0756))
    assert d == pytest.approx(325, abs=3)


def test_haversine_symmetric_and_zero():
    a, b = (37.40, 127.10), (37.38, 127.12)
    assert haversine_km(a, b) == pytest.approx(haversine_km(b, a))
    assert haversine_km(a, a) == 0.0


def test_walk_minutes_and_distance_are_computed_with_detour():
    # 직선 1도 × 1.3 = 144.55 km 경로. 도보 4.5 km/h → 1927.38분 → 올림 1928
    leg = StraightLineRouter().leg(ORIGIN, ONE_DEG_NORTH, ["walk"])
    assert leg == Leg(mode="walk", minutes=1928, distance_km=144.55)


def test_transit_minutes_include_wait_time():
    # 144.55 km ÷ 20 km/h = 433.66분 + 대기 10분 = 443.66 → 올림 444
    leg = StraightLineRouter().leg(ORIGIN, ONE_DEG_NORTH, ["transit"])
    assert leg == Leg(mode="transit", minutes=444, distance_km=144.55)


def test_min_over_allowed_modes_picks_faster():
    # 긴 구간은 대중교통이 더 빠르다
    leg = StraightLineRouter().leg(ORIGIN, ONE_DEG_NORTH, ["walk", "transit"])
    assert leg.mode == "transit"
    assert leg.minutes == 444


def test_short_leg_walk_is_faster_than_transit():
    # 직선 0.2 km: 도보 ≈ 5.9분, 대중교통 ≈ 10.8분 → 도보
    p = _point_north_of_origin(0.2)
    leg = StraightLineRouter().leg(ORIGIN, p, ["walk", "transit"])
    assert leg.mode == "walk"
    assert leg.minutes == math.ceil(0.2 * 1.3 / 4.5 * 60)


def test_tie_goes_to_walk():
    # 직선 0.745 km → 경로 0.9685 km: 도보 12.91분, 대중교통 12.91분 → 둘 다 올림 13 (동률)
    p = _point_north_of_origin(0.745)
    router = StraightLineRouter()
    for modes in (["walk", "transit"], ["transit", "walk"]):
        leg = router.leg(ORIGIN, p, modes)
        assert leg.minutes == 13
        assert leg.mode == "walk"


def test_same_point_is_zero_minutes():
    leg = StraightLineRouter().leg((37.4, 127.1), (37.4, 127.1), ["walk", "transit"])
    assert leg == Leg(mode="walk", minutes=0, distance_km=0.0)


def test_unknown_mode_raises():
    with pytest.raises(ValueError):
        StraightLineRouter().leg(ORIGIN, ONE_DEG_NORTH, ["bus"])
    with pytest.raises(ValueError):
        StraightLineRouter().leg(ORIGIN, ONE_DEG_NORTH, ["walk", "plane"])


def test_empty_modes_raises():
    with pytest.raises(ValueError):
        StraightLineRouter().leg(ORIGIN, ONE_DEG_NORTH, [])


def test_same_input_gives_same_output():
    router = StraightLineRouter()
    results = {router.leg((37.3, 127.1), (37.41, 127.13), ["walk", "transit"]) for _ in range(10)}
    assert len(results) == 1


def test_straight_line_router_satisfies_router_protocol():
    r: Router = StraightLineRouter()
    assert isinstance(r.leg(ORIGIN, ONE_DEG_NORTH, ["walk"]), Leg)


def test_leg_is_frozen():
    leg = Leg(mode="walk", minutes=1, distance_km=0.1)
    with pytest.raises(Exception):
        leg.minutes = 2  # type: ignore[misc]
