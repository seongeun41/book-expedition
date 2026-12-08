"""도서관 정보나루 접근 계층 (decisions.md D15).

`books.py`·`holdings.py`는 이 모듈의 `D4LClient`만 쓴다. 응답은 원본 JSON(`response` 포함) 그대로다.

- `LiveD4LClient`   : http://data4library.kr/api/{endpoint} 호출. 오류·로그에서 키를 가린다.
- `FixtureD4LClient`: tests/fixtures/d4l/{endpoint}.json 의 `entries`에서 꺼낸다.
- `CachedD4LClient` : 하루 캐시 + 호출 수 카운터. 위 둘을 모두 감쌀 수 있다. 여러 스레드에서 함께 써도 된다.
- `parallel_map`    : 정보나루 호출을 `D4L_CONCURRENCY`개(기본 3, 1이면 순차)까지 동시에. 결과는 입력 순서 그대로.

`live`에서 실패해도 목업으로 바꾸지 않는다 (가짜 소장 정보가 사용자에게 나가면 안 됨).
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Any, Callable, Protocol, TypeVar

import httpx

from .config import CACHE, FIXTURES, get_setting, mask
from .models import KST

BASE_URL = "http://data4library.kr/api/"
ENDPOINTS = ("libSrch", "srchBooks", "libSrchByBook", "bookExist")
_KEY_EXCLUDE = {"authKey", "format", "pageNo", "pageSize"}
DAILY_SOFT_LIMIT = 300  # D13-8: 넘으면 반경 확장을 건너뛴다 (R8: 400 → 300, 본 요청 몫을 남긴다)
DAILY_HARD_LIMIT = 500  # IP 미등록 한도 (기본값. 한도가 늘면 환경 변수 D4L_DAILY_LIMIT, D35)
SOFT_RATIO = DAILY_SOFT_LIMIT / DAILY_HARD_LIMIT  # 확장 생략 기준 = 하루 한도의 60%
# 자주 바뀌지 않는 조회는 7일 캐시 (D35): 제목→ISBN(srchBooks), 소장 도서관(libSrchByBook), 도서관 목록(libSrch).
# 대출 가능 여부(bookExist)는 정보나루가 하루 단위로 갱신하므로 하루 캐시 그대로.
WEEKLY_ENDPOINTS = frozenset({"srchBooks", "libSrchByBook", "libSrch"})
WEEKLY_DAYS = 7
LIMIT_MESSAGE = (
    "오늘 정보나루 조회 한도에 닿았습니다. 오늘 이미 조회한 책 목록은 다시 볼 수 있고, 새 목록은 내일 가능합니다."
)
DEFAULT_CONCURRENCY = 3  # 정보나루 이용 안내에 초당 제한이 적혀 있지 않아 보수적으로 (R7)
MAX_CONCURRENCY = 6

def daily_hard_limit() -> int:
    """하루 호출 상한. 기본 500(IP 미등록). 등록 뒤 늘어난 한도를 확인하면 D4L_DAILY_LIMIT로 준다 (D35)."""
    try:
        v = int(get_setting("D4L_DAILY_LIMIT", str(DAILY_HARD_LIMIT)))
    except ValueError:
        return DAILY_HARD_LIMIT
    return v if v > 0 else DAILY_HARD_LIMIT


def daily_soft_limit() -> int:
    """넘으면 반경 확장 재계산을 건너뛰는 기준 (하루 상한의 60%, 기본 300)."""
    return int(daily_hard_limit() * SOFT_RATIO)


_T = TypeVar("_T")
_R = TypeVar("_R")


class D4LError(RuntimeError):
    """정보나루가 오류를 돌려줬거나 호출에 실패했다 (메시지는 키가 가려져 있음)."""


class D4LLimitReached(D4LError):
    """오늘 호출 한도에 닿아 새로 부르지 않았다."""


class FixtureMissing(KeyError):
    """목업에 없는 요청. 빠진 픽스처가 조용히 지나가지 않게 한다."""


def concurrency() -> int:
    """`D4L_CONCURRENCY` (기본 3, 1이면 순차, 최대 6). 숫자가 아니면 기본값."""
    raw = get_setting("D4L_CONCURRENCY", str(DEFAULT_CONCURRENCY)).strip()
    try:
        n = int(raw)
    except ValueError:
        return DEFAULT_CONCURRENCY
    return max(1, min(MAX_CONCURRENCY, n))


def parallel_map(fn: Callable[[_T], _R], items: list[_T], workers: int | None = None) -> list[_R]:
    """`fn`을 항목마다 부르고 결과를 **입력 순서대로** 돌려준다 (순차 실행과 같은 결과).

    오류가 나면 입력 순서로 가장 앞선 항목의 오류를 올린다. 아직 시작하지 않은 항목은 취소한다.
    """
    items = list(items)
    n = concurrency() if workers is None else max(1, workers)
    if n == 1 or len(items) <= 1:
        return [fn(x) for x in items]
    with ThreadPoolExecutor(max_workers=min(n, len(items)), thread_name_prefix="d4l") as ex:
        return list(ex.map(fn, items))


class D4LClient(Protocol):
    def get(self, endpoint: str, params: dict[str, str]) -> dict: ...


def canonical_key(params: dict[str, Any]) -> str:
    """authKey·format·pageNo·pageSize를 뺀 파라미터를 이름순 `k=v&k=v`로 (D15)."""
    items = sorted((k, str(v)) for k, v in params.items() if k not in _KEY_EXCLUDE and v is not None)
    return "&".join(f"{k}={v}" for k, v in items)


def response_error(payload: dict) -> str | None:
    resp = payload.get("response") if isinstance(payload, dict) else None
    if not isinstance(resp, dict):
        return "응답에 response가 없음"
    err = resp.get("error")
    return str(err) if err else None


def is_upstream_limit(err: str) -> bool:
    """정보나루가 하루 한도로 막은 응답인가 ("1일 500건 이상 요청 시 IP 등록이 필요합니다…", 2026-12-08 확인)."""
    return "IP" in err and ("500" in err or "등록" in err)


_EGRESS: list[str] = []


def egress_hint() -> str:
    """`BOOKEXP_SHOW_EGRESS_IP=1`이면 이 서버가 밖으로 나갈 때 쓰는 IP를 덧붙인다 (정보나루 IP 등록용, 운영자만 켠다)."""
    if get_setting("BOOKEXP_SHOW_EGRESS_IP", "").strip() != "1":
        return ""
    if not _EGRESS:
        try:
            _EGRESS.append(httpx.get("https://api.ipify.org", timeout=5).text.strip()[:45])
        except httpx.HTTPError:
            return " (운영자용: 서버 IP 확인 실패)"
    return f" (운영자용: 정보나루에 등록할 서버 IP {_EGRESS[0]})"


class LiveD4LClient:
    def __init__(self, auth_key: str, *, timeout: float = 20.0, transport: httpx.BaseTransport | None = None):
        if not auth_key:
            raise D4LError("정보나루 인증키(DATA4LIBRARY_API_KEY)가 없습니다")
        self._key = auth_key
        self._http = httpx.Client(base_url=BASE_URL, timeout=timeout, transport=transport)

    def _mask(self, text: str) -> str:
        return mask(text, [self._key])

    def get(self, endpoint: str, params: dict[str, str]) -> dict:
        if endpoint not in ENDPOINTS:
            raise ValueError(f"모르는 엔드포인트: {endpoint}")
        query = {**{k: str(v) for k, v in params.items() if v is not None}, "authKey": self._key, "format": "json"}
        try:
            r = self._http.get(endpoint, params=query)
            r.raise_for_status()
            payload = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise D4LError(self._mask(f"{endpoint} 호출 실패: {e!r}")) from None
        err = response_error(payload)
        if err:
            if is_upstream_limit(err):  # 정보나루 쪽 하루 한도 (IP 미등록 500건): 사용자에게는 한도 안내만
                raise D4LLimitReached(LIMIT_MESSAGE + egress_hint())
            raise D4LError(self._mask(f"{endpoint} 오류: {err}"))
        return payload


class FixtureD4LClient:
    def __init__(self, root: pathlib.Path | None = None):
        self.root = root or (FIXTURES / "d4l")
        self._files: dict[str, dict] = {}
        self.requests: list[tuple[str, str]] = []

    def _entries(self, endpoint: str) -> dict:
        if endpoint not in self._files:
            path = self.root / f"{endpoint}.json"
            data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"entries": {}}
            self._files[endpoint] = data.get("entries", {})
        return self._files[endpoint]

    def get(self, endpoint: str, params: dict[str, str]) -> dict:
        if endpoint not in ENDPOINTS:
            raise ValueError(f"모르는 엔드포인트: {endpoint}")
        key = canonical_key(params)
        self.requests.append((endpoint, key))
        entries = self._entries(endpoint)
        if key in entries:
            return json.loads(json.dumps(entries[key]))  # 복사본
        if endpoint == "bookExist":
            return {
                "response": {
                    "request": {"isbn13": str(params.get("isbn13", "")), "libCode": str(params.get("libCode", ""))},
                    "result": {"hasBook": "N", "loanAvailable": "N"},
                }
            }
        raise FixtureMissing(f"목업 없음: {endpoint} {key}")


# 같은 프로세스의 모든 CachedD4LClient가 함께 쓰는 잠금 (스레드 병렬 호출, R7·L8).
_STATE_LOCK = threading.Lock()  # _calls.json 읽기·쓰기와 예약 수
_PENDING: dict[str, int] = {}  # 날짜 폴더 → 지금 진행 중인(예약한) 호출 수
_KEY_LOCKS: dict[str, threading.Lock] = {}  # 캐시 파일 경로 → 같은 요청을 한 번만 부르게 하는 잠금


def _key_lock(path: pathlib.Path) -> threading.Lock:
    with _STATE_LOCK:
        return _KEY_LOCKS.setdefault(str(path), threading.Lock())


class CachedD4LClient:
    """하루 캐시: data/processed/cache/d4l/{YYYY-MM-DD}/{endpoint}/{sha1(정규 키)}.json.

    같은 날 같은 요청은 inner를 부르지 않는다. 오류 응답은 캐시하지 않는다.
    호출 수는 같은 날 폴더의 `_calls.json`에 쌓는다.

    여러 스레드에서 불러도 된다: 같은 요청은 요청별 잠금으로 한 번만 부르고(뒤 스레드는 캐시를 읽음),
    한도는 "예약" 방식으로 본다 — 호출 전에 잠금 안에서 (기록된 수 + 진행 중인 수 + 1) > 한도면 오류.
    """

    def __init__(
        self,
        inner: D4LClient,
        cache_dir: pathlib.Path | None = None,
        clock: Callable[[], datetime] | None = None,
        hard_limit: int | None = None,
    ):
        self.inner = inner
        self.cache_dir = cache_dir or (CACHE / "d4l")
        self.clock = clock or (lambda: datetime.now(KST))
        self.hard_limit = hard_limit if hard_limit is not None else daily_hard_limit()

    def today(self) -> date:
        now = self.clock()
        return (now.astimezone(KST) if now.tzinfo else now.replace(tzinfo=KST)).date()

    def as_of(self) -> date:
        """대출 가능 여부의 기준일 = 캐시 날짜 - 1일 (정보나루는 전날 기준)."""
        return self.today() - timedelta(days=1)

    def _day_dir(self) -> pathlib.Path:
        return self.cache_dir / self.today().isoformat()

    def _calls_path(self) -> pathlib.Path:
        return self._day_dir() / "_calls.json"

    def calls_today(self) -> dict[str, int]:
        p = self._calls_path()
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def total_calls_today(self) -> int:
        with _STATE_LOCK:  # 다른 스레드가 _calls.json을 쓰는 중이 아닐 때 읽는다
            return self.calls_today().get("total", 0)

    def _count(self, endpoint: str) -> None:
        """호출 1건을 기록한다. `_STATE_LOCK` 안에서만 부른다."""
        calls = self.calls_today()
        calls[endpoint] = calls.get(endpoint, 0) + 1
        calls["total"] = calls.get("total", 0) + 1
        _atomic_write(self._calls_path(), json.dumps(calls, ensure_ascii=False, sort_keys=True, indent=1))

    def _reserve(self, day: str) -> None:
        with _STATE_LOCK:
            pending = _PENDING.get(day, 0)
            if self.calls_today().get("total", 0) + pending + 1 > self.hard_limit:
                raise D4LLimitReached(LIMIT_MESSAGE)
            _PENDING[day] = pending + 1

    def _settle(self, day: str, endpoint: str | None) -> None:
        """예약을 푼다. `endpoint`가 있으면 호출 1건으로 기록한다."""
        with _STATE_LOCK:
            left = _PENDING.get(day, 1) - 1
            if left > 0:
                _PENDING[day] = left
            else:
                _PENDING.pop(day, None)
            if endpoint is not None:
                self._count(endpoint)

    def get(self, endpoint: str, params: dict[str, str]) -> dict:
        key = canonical_key(params)
        day_dir = self._day_dir()
        path = day_dir / endpoint / (hashlib.sha1(key.encode("utf-8")).hexdigest() + ".json")
        with _key_lock(path):  # 같은 요청이 동시에 오면 하나만 부르고 나머지는 캐시를 읽는다
            if path.exists():
                return json.loads(path.read_text(encoding="utf-8"))["response"]
            older = self._weekly_hit(endpoint, path.name)
            if older is not None:
                return json.loads(older.read_text(encoding="utf-8"))["response"]
            return self._fetch(endpoint, params, path, str(day_dir))

    def _weekly_hit(self, endpoint: str, name: str) -> pathlib.Path | None:
        """자주 바뀌지 않는 조회는 지난 6일 안의 가장 최근 캐시를 쓴다 (호출 0건, D35). 복사하지 않으므로 7일이 지나면 다시 부른다."""
        if endpoint not in WEEKLY_ENDPOINTS:
            return None
        today = self.today()
        for back in range(1, WEEKLY_DAYS):
            p = self.cache_dir / (today - timedelta(days=back)).isoformat() / endpoint / name
            if p.exists():
                return p
        return None

    def _fetch(self, endpoint: str, params: dict[str, str], path: pathlib.Path, day: str) -> dict:
        self._reserve(day)
        try:
            payload = self.inner.get(endpoint, params)
        except BaseException:
            self._settle(day, None)  # inner가 실패하면 지금처럼 세지 않는다
            raise
        self._settle(day, endpoint)
        if response_error(payload):
            return payload
        record = {
            "params": {k: str(v) for k, v in sorted(params.items()) if k not in ("authKey",)},
            "fetched_at": self.clock().isoformat(),
            "response": payload,
        }
        _atomic_write(path, json.dumps(record, ensure_ascii=False, indent=1))
        return payload


def _atomic_write(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def make_client(
    mode: str | None = None,
    *,
    cache_dir: pathlib.Path | None = None,
    clock: Callable[[], datetime] | None = None,
    fixture_root: pathlib.Path | None = None,
) -> CachedD4LClient:
    """`D4L_MODE`(fixture|live, 기본 live)에 맞는 캐시 클라이언트. live 실패 시 목업으로 바꾸지 않는다."""
    mode = (mode or get_setting("D4L_MODE", "live")).lower()
    if mode == "fixture":
        inner: D4LClient = FixtureD4LClient(fixture_root)
        cache_dir = cache_dir or (CACHE / "d4l_fixture")
    elif mode == "live":
        inner = LiveD4LClient(get_setting("DATA4LIBRARY_API_KEY"))
    else:
        raise ValueError(f"D4L_MODE는 fixture 또는 live: {mode!r}")
    return CachedD4LClient(inner, cache_dir=cache_dir, clock=clock)
