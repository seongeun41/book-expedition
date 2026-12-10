"""D35: 자주 안 바뀌는 정보나루 조회는 7일 캐시, 하루 한도 설정, 서버 안 주간 갱신·아침 미리 채우기."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from bookexp import d4l, refresh
from bookexp.models import KST


class CountingInner:
    def __init__(self):
        self.calls: list[str] = []

    def get(self, endpoint, params):
        self.calls.append(endpoint)
        return {"response": {"endpoint": endpoint, "n": len(self.calls)}}


def _client(tmp_path, inner, day):
    return d4l.CachedD4LClient(inner, cache_dir=tmp_path, clock=lambda: datetime(2026, 12, day, 9, tzinfo=KST),
                               hard_limit=500)


def test_weekly_endpoints_reuse_cache_for_7_days_but_bookexist_is_daily(tmp_path):
    inner = CountingInner()
    p_books = {"keyword": "구름빵"}
    p_exist = {"isbn13": "9788900000000", "libCode": "141001"}
    first = _client(tmp_path, inner, 8)
    first.get("srchBooks", p_books)
    first.get("libSrchByBook", {"isbn": "9788900000000", "region": "31"})
    first.get("bookExist", p_exist)
    assert inner.calls == ["srchBooks", "libSrchByBook", "bookExist"]

    later = _client(tmp_path, inner, 14)  # 6일 뒤: 주간 캐시 사용, 대출 가능은 새로
    assert later.get("srchBooks", p_books) == first.get("srchBooks", p_books)
    later.get("libSrchByBook", {"isbn": "9788900000000", "region": "31"})
    later.get("bookExist", p_exist)
    assert inner.calls == ["srchBooks", "libSrchByBook", "bookExist", "bookExist"]
    assert later.total_calls_today() == 1  # 캐시에서 읽은 것은 호출로 세지 않는다

    expired = _client(tmp_path, inner, 15)  # 7일 뒤: 다시 부른다
    expired.get("srchBooks", p_books)
    assert inner.calls[-1] == "srchBooks"


def test_daily_limit_from_env(monkeypatch):
    monkeypatch.delenv("D4L_DAILY_LIMIT", raising=False)
    assert d4l.daily_hard_limit() == 500 and d4l.daily_soft_limit() == 300
    monkeypatch.setenv("D4L_DAILY_LIMIT", "3000")
    assert d4l.daily_hard_limit() == 3000 and d4l.daily_soft_limit() == 1800
    from bookexp.solver import expansion_call_limit

    assert expansion_call_limit() == 1800
    monkeypatch.setenv("D4L_DAILY_LIMIT", "abc")
    assert d4l.daily_hard_limit() == 500


@pytest.fixture
def status_file(tmp_path, monkeypatch):
    monkeypatch.setattr(refresh, "STATUS", tmp_path / "refresh_status.json")
    calls = []
    monkeypatch.setattr(refresh, "refresh_hours", lambda now: calls.append(now) or {"hours": "갱신"})
    return calls


def test_tick_refreshes_weekly(status_file, monkeypatch):
    monkeypatch.setenv("BOOKEXP_REFRESH_DAYS", "7")
    t0 = datetime(2026, 12, 8, 20, tzinfo=KST)
    refresh.tick(t0)
    refresh.tick(t0 + timedelta(days=6, hours=23))
    assert len(status_file) == 1
    refresh.tick(t0 + timedelta(days=7))
    assert len(status_file) == 2
    assert refresh.load_status()["refresh"] == {"hours": "갱신"}


def test_prewarm_only_when_limit_raised(status_file, monkeypatch):
    planned = []
    monkeypatch.setattr(refresh, "prewarm", lambda plan: planned.append(1) or {"done": ["s1"], "skipped": []})
    morning = datetime(2026, 12, 9, 7, tzinfo=KST)
    monkeypatch.setenv("D4L_DAILY_LIMIT", "500")
    refresh.tick(morning, plan=lambda raw: None)
    assert planned == []  # 한도 500: 미리 채우지 않는다
    monkeypatch.setenv("D4L_DAILY_LIMIT", "3000")
    refresh.tick(morning.replace(hour=5), plan=lambda raw: None)
    assert planned == []  # 06시 전
    refresh.tick(morning, plan=lambda raw: None)
    refresh.tick(morning + timedelta(hours=1), plan=lambda raw: None)
    assert planned == [1]  # 하루 한 번


def test_prewarm_skips_failures(monkeypatch, tmp_path):
    f = tmp_path / "demo.json"
    f.write_text('{"requests": [{"id": "s1", "request": {}}, {"id": "s2", "request": {}}]}', encoding="utf-8")
    monkeypatch.setattr(refresh, "DEMO_REQUESTS", f)

    def plan(raw):
        if "books" not in raw:
            raise ValueError("지난 날짜")

    assert refresh.prewarm(plan) == {"done": [], "skipped": ["s1: ValueError", "s2: ValueError"]}


def test_demo_requests_match_live_scenarios():
    import json

    from bookexp.config import ROOT

    demo = json.loads((ROOT / "data" / "demo_requests.json").read_text(encoding="utf-8"))["requests"]
    for r in demo:
        if "date" not in r["request"]:  # 날짜 없는 주 시연 문장(오늘·지금)은 고정 시나리오가 없다
            continue
        sc = json.loads((ROOT / "tests" / "scenarios" / "live" / f"{r['id']}.json").read_text(encoding="utf-8"))
        assert r["request"] == sc["request"]


def test_refresh_without_gg_key_keeps_image_data(monkeypatch, tmp_path):
    monkeypatch.setattr(refresh, "get_setting", lambda name, default="": "" if name == "GG_DATA_API_KEY" else default)

    class FakeCheck:
        @staticmethod
        def main(argv):
            print("변화 없음 — 테스트")
            return 0

    monkeypatch.setattr(refresh, "_scripts", lambda: (None, FakeCheck))
    res = refresh.refresh_hours(datetime(2026, 12, 8, tzinfo=KST))
    assert res["hours"].startswith("건너뜀") and res["homepage_check"] == "변화 없음"


def test_prewarm_fills_today_for_dateless_request(monkeypatch, tmp_path):
    f = tmp_path / "demo.json"
    f.write_text('{"requests": [{"id": "now", "request": {"books": ["구름빵"]}},'
                 ' {"id": "s2", "request": {"books": ["구름빵"], "date": "2026-12-18"}}]}', encoding="utf-8")
    monkeypatch.setattr(refresh, "DEMO_REQUESTS", f)
    seen = []
    refresh.prewarm(lambda raw: seen.append(raw["date"]))
    from datetime import datetime

    from bookexp.models import KST
    assert seen == [datetime.now(KST).date().isoformat(), "2026-12-18"]
