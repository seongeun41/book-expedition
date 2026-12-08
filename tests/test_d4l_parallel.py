"""R7·R8: 정보나루 호출 병렬화 — 결과는 순차와 같고, 호출 수·한도는 스레드에서도 맞는다. 실제 호출 없음."""
import json
import threading
import time
from collections import Counter
from datetime import datetime

import pytest

from bookexp import d4l
from bookexp.books import resolve_books
from bookexp.config import FIXTURES
from bookexp.d4l import (
    LIMIT_MESSAGE,
    CachedD4LClient,
    D4LError,
    D4LLimitReached,
    FixtureD4LClient,
    canonical_key,
    concurrency,
    parallel_map,
)
from bookexp.holdings import lookup_holdings
from bookexp.models import KST, BookQuery, Library

AZIT = (37.3957, 127.1105)
NOW = datetime(2026, 12, 16, 9, 0, tzinfo=KST)
REGION = {"region": "MOCK"}
TITLES = ["구름빵", "어린 왕자", "아몬드", "긴긴밤", "불편한 편의점"]


class SlowInner:
    """목업 앞에 지연을 넣은 가짜 클라이언트. 먼저 온 요청일수록 오래 걸려 완료 순서가 뒤집힌다.

    동시에 진행 중인 호출 수의 최댓값(`peak`)을 잰다.
    """

    def __init__(self, base=None, first_delay=0.03):
        self.base = base or FixtureD4LClient()
        self.first_delay = first_delay
        self.requests: list[tuple[str, str]] = []
        self._lock = threading.Lock()
        self._active = 0
        self.peak = 0

    def get(self, endpoint, params):
        with self._lock:
            self.requests.append((endpoint, canonical_key(params)))
            delay = max(0.0, self.first_delay - 0.002 * len(self.requests))
            self._active += 1
            self.peak = max(self.peak, self._active)
        try:
            time.sleep(delay)
            return self.base.get(endpoint, params)
        finally:
            with self._lock:
                self._active -= 1


@pytest.fixture(scope="module")
def libraries():
    rows = json.loads((FIXTURES / "library_master.mock.json").read_text(encoding="utf-8"))
    return [Library.model_validate(r) for r in rows]


def _queries():
    return [BookQuery(title=t) for t in TITLES]


# ── parallel_map / concurrency ─────────────────────────────────────


def test_parallel_map_keeps_input_order():
    items = list(range(12))

    def slow_square(x):
        time.sleep(0.002 * (12 - x))  # 앞 항목이 늦게 끝난다
        return x * x

    assert parallel_map(slow_square, items, workers=6) == [x * x for x in items]
    assert parallel_map(slow_square, items, workers=1) == [x * x for x in items]
    assert parallel_map(slow_square, [], workers=6) == []


def test_parallel_map_raises_first_error_in_input_order():
    def fn(x):
        time.sleep(0.02 if x == 2 else 0)
        if x in (2, 5):
            raise D4LError(f"오류 {x}")
        return x

    with pytest.raises(D4LError, match="오류 2"):
        parallel_map(fn, list(range(8)), workers=4)


def test_concurrency_setting(monkeypatch):
    monkeypatch.delenv("D4L_CONCURRENCY", raising=False)
    monkeypatch.setattr(d4l, "get_setting", lambda name, default="": default)
    assert concurrency() == 3  # 기본은 보수적으로 3
    for raw, want in [("1", 1), ("6", 6), ("50", 6), ("0", 1), ("-2", 1), ("abc", 3)]:
        monkeypatch.setattr(d4l, "get_setting", lambda name, default="", raw=raw: raw)
        assert concurrency() == want


# ── 병렬 결과 = 순차 결과 ───────────────────────────────────────────


def _run(tmp_path, monkeypatch, libraries, workers, radius=5.0):
    monkeypatch.setenv("D4L_CONCURRENCY", str(workers))
    inner = SlowInner()
    client = CachedD4LClient(inner, cache_dir=tmp_path, clock=lambda: NOW)
    resolved = resolve_books(client, _queries())
    holdings = lookup_holdings(client, resolved.works, libraries, AZIT, radius, REGION)
    return resolved, holdings, client, inner


def test_parallel_equals_sequential(tmp_path, monkeypatch, libraries):
    seq_books, seq_hold, seq_client, seq_inner = _run(tmp_path / "seq", monkeypatch, libraries, 1)
    par_books, par_hold, par_client, par_inner = _run(tmp_path / "par", monkeypatch, libraries, 3)
    assert par_books == seq_books
    assert par_hold == seq_hold
    # 호출 수 합계와 호출한 요청(집합)이 같다
    assert Counter(par_inner.requests) == Counter(seq_inner.requests)
    assert len(par_inner.requests) == len(set(par_inner.requests))  # 같은 요청을 두 번 부르지 않는다
    assert par_client.calls_today() == seq_client.calls_today()
    assert par_client.total_calls_today() == len(par_inner.requests) == par_hold.calls_today
    # 정말 동시에 불렀고, 설정값을 넘지 않았다
    assert seq_inner.peak == 1
    assert 1 < par_inner.peak <= 3


def test_parallel_same_day_rerun_makes_zero_calls(tmp_path, monkeypatch, libraries):
    _, first, client, inner = _run(tmp_path, monkeypatch, libraries, 6)
    n = len(inner.requests)
    again_client = CachedD4LClient(inner, cache_dir=tmp_path, clock=lambda: NOW)
    works = resolve_books(again_client, _queries()).works
    again = lookup_holdings(again_client, works, libraries, AZIT, 5.0, REGION)
    assert len(inner.requests) == n  # 같은 날 재실행은 0건
    assert again == first and again.calls_today == n


def test_plain_client_counts_calls_in_parallel(monkeypatch, libraries):
    from datetime import date

    def run(workers):
        monkeypatch.setenv("D4L_CONCURRENCY", str(workers))
        inner = SlowInner()
        works = resolve_books(FixtureD4LClient(), _queries()).works
        return lookup_holdings(inner, works, libraries, AZIT, 3.0, REGION, today=date(2026, 12, 16)), inner

    (seq, seq_inner), (par, par_inner) = run(1), run(6)
    assert par == seq and par.calls_today == len(par_inner.requests) == 19


# ── 캐시 클라이언트: 같은 요청 한 번, 한도 예약 ──────────────────────


def test_same_request_concurrently_calls_once(tmp_path):
    inner = SlowInner()
    client = CachedD4LClient(inner, cache_dir=tmp_path, clock=lambda: NOW)
    p = {"isbn": "9790000000011", "region": "MOCK"}
    out = parallel_map(lambda _: client.get("libSrchByBook", p), list(range(6)), workers=6)
    assert all(o == out[0] for o in out)
    assert len(inner.requests) == 1 and client.total_calls_today() == 1


def test_hard_limit_reserved_across_threads(tmp_path):
    inner = SlowInner(first_delay=0.05)
    client = CachedD4LClient(inner, cache_dir=tmp_path, clock=lambda: NOW, hard_limit=5)
    params = [{"isbn13": f"97900000000{i:02d}", "libCode": "MOCK_sn-pg"} for i in range(20)]
    results: list[str] = []
    lock = threading.Lock()

    def call(p):
        try:
            client.get("bookExist", p)
            r = "ok"
        except D4LLimitReached as e:
            r = str(e)
        with lock:
            results.append(r)

    parallel_map(call, params, workers=6)
    assert results.count("ok") == 5 and len(inner.requests) == 5  # 한도를 넘겨 부르지 않는다
    assert results.count(LIMIT_MESSAGE) == 15
    assert client.calls_today() == {"bookExist": 5, "total": 5}
    # 한도에 닿아도 이미 조회한 것은 캐시에서 다시 볼 수 있다
    done = [p for p in params if ("bookExist", canonical_key(p)) in inner.requests]
    assert client.get("bookExist", done[0])["response"]["result"]["hasBook"] in ("Y", "N")
    assert len(inner.requests) == 5


def test_limit_message_text(tmp_path):
    c = CachedD4LClient(FixtureD4LClient(), cache_dir=tmp_path, clock=lambda: NOW, hard_limit=0)
    with pytest.raises(D4LError) as e:
        c.get("bookExist", {"isbn13": "9790000000011", "libCode": "MOCK_sn-pg"})
    assert str(e.value) == (
        "오늘 정보나루 조회 한도에 닿았습니다. 오늘 이미 조회한 책 목록은 다시 볼 수 있고, 새 목록은 내일 가능합니다."
    )


def test_soft_limit_lowered():
    assert d4l.DAILY_SOFT_LIMIT == 300 and d4l.DAILY_HARD_LIMIT == 500


def test_inner_failure_releases_reservation(tmp_path):
    class Boom:
        def get(self, endpoint, params):
            raise D4LError("호출 실패")

    c = CachedD4LClient(Boom(), cache_dir=tmp_path, clock=lambda: NOW, hard_limit=1)
    for _ in range(3):  # 실패한 호출은 세지 않고 예약도 남기지 않는다 → 한도 오류가 아니라 원래 오류
        with pytest.raises(D4LError, match="호출 실패"):
            c.get("libSrch", {"region": "31"})
    assert c.total_calls_today() == 0


def test_upstream_daily_limit_becomes_limit_message(monkeypatch):
    """정보나루가 하루 한도(IP 미등록 500건)로 막으면 원문 대신 한도 안내 (2026-12-08 실제 응답 문구)."""
    import httpx
    from bookexp import d4l

    body = {"response": {"error": "1일 500건 이상 요청 시 IP 등록이 필요합니다. 등록 후 IP를 확인하시기 바랍니다."}}
    client = d4l.LiveD4LClient("secret-key", transport=httpx.MockTransport(lambda req: httpx.Response(200, json=body)))
    monkeypatch.setenv("BOOKEXP_SHOW_EGRESS_IP", "")
    with pytest.raises(d4l.D4LLimitReached) as e:
        client.get("bookExist", {"isbn13": "9780000000001", "libCode": "1"})
    assert str(e.value) == d4l.LIMIT_MESSAGE and "secret-key" not in str(e.value)
    monkeypatch.setenv("BOOKEXP_SHOW_EGRESS_IP", "1")
    monkeypatch.setattr(d4l, "_EGRESS", ["203.0.113.7"])
    with pytest.raises(d4l.D4LLimitReached, match="서버 IP 203.0.113.7"):
        client.get("bookExist", {"isbn13": "9780000000001", "libCode": "1"})
    assert not d4l.is_upstream_limit("API 활성화 상태가 아닙니다")
