"""임시 이동 시간 계산기 (T08).

카카오맵 길찾기로 바꿀 수 있도록 `Router` 인터페이스를 고정한다.
구현체는 `leg(a, b, modes)`만 제공하면 된다.

규칙 (decisions.md D10·D11):
- 이동 시간은 분 단위 올림 정수, 거리는 소수 둘째 자리.
- 구간 이동 시간 = 허용된 수단 중 최솟값, 동률이면 walk.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol, Sequence

EARTH_RADIUS_KM = 6371.0088
DETOUR_FACTOR = 1.3  # 직선거리 -> 경로 거리 보정

WALK_SPEED_KMH = 4.5
TRANSIT_SPEED_KMH = 20.0
TRANSIT_WAIT_MIN = 10

KNOWN_MODES = ("walk", "transit")

LatLng = tuple[float, float]


def haversine_km(a: LatLng, b: LatLng) -> float:
    """두 (lat, lng) 지점의 구면 직선거리(km)."""
    lat1, lng1 = math.radians(a[0]), math.radians(a[1])
    lat2, lng2 = math.radians(b[0]), math.radians(b[1])
    dlat = lat2 - lat1
    dlng = lng2 - lng1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))


@dataclass(frozen=True)
class Leg:
    mode: str
    minutes: int
    distance_km: float


class Router(Protocol):
    def leg(self, a: LatLng, b: LatLng, modes: Sequence[str]) -> Leg: ...


def _check_modes(modes: Sequence[str]) -> None:
    if not modes:
        raise ValueError("허용된 이동 수단이 없습니다")
    for m in modes:
        if m not in KNOWN_MODES:
            raise ValueError(f"알 수 없는 이동 수단: {m!r}")


class StraightLineRouter:
    """직선거리 × 1.3을 경로 거리로 보고 속도로 나눈 임시 계산기."""

    def leg(self, a: LatLng, b: LatLng, modes: Sequence[str]) -> Leg:
        _check_modes(modes)

        straight = haversine_km(a, b)
        if straight == 0.0:
            # 같은 지점: 어떤 수단이든 0분, 동률 규칙에 따라 walk
            return Leg(mode="walk", minutes=0, distance_km=0.0)

        path_km = straight * DETOUR_FACTOR
        minutes_by_mode = {
            "walk": math.ceil(path_km / WALK_SPEED_KMH * 60),
            "transit": math.ceil(TRANSIT_WAIT_MIN + path_km / TRANSIT_SPEED_KMH * 60),
        }

        # 최솟값 선택, 동률이면 walk 우선
        best_mode = min(
            set(modes),
            key=lambda m: (minutes_by_mode[m], 0 if m == "walk" else 1),
        )
        return Leg(
            mode=best_mode,
            minutes=minutes_by_mode[best_mode],
            distance_km=round(path_km, 2),
        )
