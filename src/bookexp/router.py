"""이동 시간 계산기 (T08, decisions.md D10·D11·D27).

`Router.leg(a, b, modes, depart)`가 한 구간(출발지→도서관, 도서관→도서관)의 시간을 준다.
솔버는 구간을 이어 붙인다: 다음 도착 = 앞 도착 + 머무는 시간 + 다음 구간.

- StraightLineRouter: 직선거리 × 1.3을 경로 거리로 보고 수단별 속도로 나눈 추정 (모든 수단).
- KakaoCarRouter: 자동차 구간만 카카오모빌리티 길찾기로 (출발 시각이 미래면 '미래 운행 정보 길찾기',
  지금이면 실시간 길찾기). 도보·자전거·대중교통은 카카오 공개 REST API가 없어 추정을 쓴다.
  실패·한도 초과면 추정으로 돌아가고 구간에 source="estimate"를 남긴다. 하루 캐시라 같은 날 같은 입력은 같은 결과.

규칙: 이동 시간은 분 단위 올림 정수, 거리는 소수 둘째 자리. 도보가 허용되고 도보 {WALK_PREFER_MAX_MIN}분
이하면 도보 (900m를 "대중교통 14분"이라 하지 않게, D30). 그 밖에는 허용된 수단 중 최솟값,
동률이면 MODES 순서(도보 > 자전거 > 대중교통 > 자동차)로 앞쪽.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import pathlib
import ssl
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Protocol, Sequence

import httpx

from .config import CACHE, get_setting, mask
from .models import KST, MODES

EARTH_RADIUS_KM = 6371.0088
DETOUR_FACTOR = 1.3  # 직선거리 -> 경로 거리 보정

WALK_SPEED_KMH = 4.5
BIKE_SPEED_KMH = 13.0
BIKE_OVERHEAD_MIN = 2  # 자전거 꺼내기·세우기
TRANSIT_SPEED_KMH = 20.0
TRANSIT_WAIT_MIN = 10
CAR_SPEED_KMH = 25.0  # 시내 평균 (신호 포함)
CAR_OVERHEAD_MIN = 3  # 주차
WALK_PREFER_MAX_MIN = 20  # 도보가 이 시간 이하면 더 빠른 수단이 있어도 도보 (D30)

KNOWN_MODES = MODES

LatLng = tuple[float, float]
log = logging.getLogger(__name__)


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
    source: str = "estimate"  # estimate | kakao


class Router(Protocol):
    def leg(self, a: LatLng, b: LatLng, modes: Sequence[str], depart: datetime | None = None) -> Leg: ...


def _check_modes(modes: Sequence[str]) -> None:
    if not modes:
        raise ValueError("허용된 이동 수단이 없습니다")
    for m in modes:
        if m not in KNOWN_MODES:
            raise ValueError(f"알 수 없는 이동 수단: {m!r}")


def _best(legs: Sequence[Leg]) -> Leg:
    """도보 20분 이하면 도보, 아니면 최솟값 (동률이면 MODES 순서로 앞쪽)."""
    walk = [lg for lg in legs if lg.mode == "walk" and lg.minutes <= WALK_PREFER_MAX_MIN]
    if walk:
        return walk[0]
    return min(legs, key=lambda lg: (lg.minutes, KNOWN_MODES.index(lg.mode)))


def estimate_minutes(path_km: float, mode: str) -> int:
    return {
        "walk": math.ceil(path_km / WALK_SPEED_KMH * 60),
        "bike": math.ceil(BIKE_OVERHEAD_MIN + path_km / BIKE_SPEED_KMH * 60),
        "transit": math.ceil(TRANSIT_WAIT_MIN + path_km / TRANSIT_SPEED_KMH * 60),
        "car": math.ceil(CAR_OVERHEAD_MIN + path_km / CAR_SPEED_KMH * 60),
    }[mode]


class StraightLineRouter:
    """직선거리 × 1.3을 경로 거리로 보고 속도로 나눈 추정 계산기 (모든 수단, 출발 시각 무관)."""

    def leg(self, a: LatLng, b: LatLng, modes: Sequence[str], depart: datetime | None = None) -> Leg:
        _check_modes(modes)
        straight = haversine_km(a, b)
        if straight == 0.0:
            # 같은 지점: 어떤 수단이든 0분, 동률 규칙에 따라 앞쪽 수단
            return Leg(mode=min(set(modes), key=KNOWN_MODES.index), minutes=0, distance_km=0.0)
        path_km = straight * DETOUR_FACTOR
        return _best([Leg(mode=m, minutes=estimate_minutes(path_km, m), distance_km=round(path_km, 2))
                      for m in set(modes)])


# ── 카카오모빌리티 자동차 길찾기 ────────────────────────────────────

KAKAO_DIRECTIONS = "https://apis-navi.kakaomobility.com/v1/directions"
KAKAO_FUTURE = "https://apis-navi.kakaomobility.com/v1/future/directions"
KAKAO_DAILY_LIMIT = 4000  # 무료 제공량(미래 운행 정보 5,000건/일, 자동차 10,000건/일)보다 낮게
FUTURE_MIN_AHEAD = timedelta(minutes=10)  # 이보다 가까우면 실시간 길찾기


class KakaoError(RuntimeError):
    """카카오 길찾기 실패 (메시지에 키 없음)."""


class KakaoCarRouter:
    """자동차 구간만 카카오모빌리티로 계산하고, 나머지 수단과 실패는 `fallback`(추정)으로."""

    def __init__(
        self,
        api_key: str,
        fallback: StraightLineRouter | None = None,
        *,
        cache_dir: pathlib.Path | None = None,
        clock: Callable[[], datetime] | None = None,
        transport: httpx.BaseTransport | None = None,
        daily_limit: int = KAKAO_DAILY_LIMIT,
        timeout: float = 10.0,
    ):
        self._key = api_key
        self.fallback = fallback or StraightLineRouter()
        self.cache_root = cache_dir or (CACHE / "kakao")
        self.clock = clock or (lambda: datetime.now(KST))
        self.daily_limit = daily_limit
        self._http = httpx.Client(timeout=timeout, transport=transport,
                                  verify=ssl.create_default_context() if transport is None else True,
                                  headers={"Authorization": f"KakaoAK {api_key}"})

    # 하루 캐시·호출 수
    def _day_dir(self) -> pathlib.Path:
        return self.cache_root / self.clock().astimezone(KST).date().isoformat()

    def calls_today(self) -> int:
        p = self._day_dir() / "_calls.json"
        return json.loads(p.read_text(encoding="utf-8")).get("total", 0) if p.exists() else 0

    def _count(self) -> None:
        d = self._day_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "_calls.json").write_text(json.dumps({"total": self.calls_today() + 1}), encoding="utf-8")

    def _request(self, a: LatLng, b: LatLng, depart: datetime | None) -> tuple[str, dict[str, str]]:
        params = {"origin": f"{a[1]},{a[0]}", "destination": f"{b[1]},{b[0]}", "priority": "RECOMMEND",
                  "summary": "true"}
        now = self.clock().astimezone(KST)
        if depart is not None and depart.astimezone(KST) - now >= FUTURE_MIN_AHEAD:
            params["departure_time"] = depart.astimezone(KST).strftime("%Y%m%d%H%M")
            return KAKAO_FUTURE, params
        return KAKAO_DIRECTIONS, params

    def car_minutes(self, a: LatLng, b: LatLng, depart: datetime | None) -> tuple[int, float] | None:
        """(분, km). 실패·한도 초과면 None (호출자는 추정으로 돌아간다)."""
        url, params = self._request(a, b, depart)
        key = hashlib.sha1(json.dumps([url, params], sort_keys=True).encode()).hexdigest()
        path = self._day_dir() / f"{key}.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            return data["minutes"], data["km"]
        if self.calls_today() >= self.daily_limit:
            return None
        try:
            self._count()
            resp = self._http.get(url, params=params)
            resp.raise_for_status()
            route = (resp.json().get("routes") or [{}])[0]
            if route.get("result_code") != 0:
                raise KakaoError(f"길찾기 결과 없음 (result_code {route.get('result_code')})")
            summary = route["summary"]
            out = {"minutes": math.ceil(summary["duration"] / 60), "km": round(summary["distance"] / 1000, 2)}
        except (httpx.HTTPError, KakaoError, KeyError, ValueError) as e:
            log.warning("카카오 길찾기 실패, 추정으로 대신함: %s", mask(str(e), [self._key]))
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**out, "url": url, "params": params}, ensure_ascii=False), encoding="utf-8")
        return out["minutes"], out["km"]

    def leg(self, a: LatLng, b: LatLng, modes: Sequence[str], depart: datetime | None = None) -> Leg:
        _check_modes(modes)
        legs = [self.fallback.leg(a, b, [m], depart) for m in sorted(set(modes), key=KNOWN_MODES.index)]
        if "car" in modes and haversine_km(a, b) > 0:
            got = self.car_minutes(a, b, depart)
            if got is not None:
                legs = [lg for lg in legs if lg.mode != "car"] + [Leg("car", got[0], got[1], "kakao")]
        return _best(legs)


def make_router(mode: str, *, clock: Callable[[], datetime] | None = None,
                cache_dir: pathlib.Path | None = None) -> StraightLineRouter | KakaoCarRouter:
    """live이고 KAKAO_REST_API_KEY가 있으면 자동차 구간은 카카오, 아니면 전부 추정."""
    key = get_setting("KAKAO_REST_API_KEY").strip() if mode == "live" else ""
    if key:
        return KakaoCarRouter(key, StraightLineRouter(), clock=clock, cache_dir=cache_dir)
    return StraightLineRouter()
