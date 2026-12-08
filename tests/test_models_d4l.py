"""T06pre: models.py(D10)와 d4l.py(D15) 테스트."""
import json
from datetime import date, datetime

import httpx
import pytest
from pydantic import ValidationError

from bookexp.d4l import (
    CachedD4LClient,
    D4LError,
    FixtureD4LClient,
    FixtureMissing,
    LiveD4LClient,
    canonical_key,
    make_client,
)
from bookexp.models import (
    KST,
    BookRequest,
    Library,
    Visit,
    VisitBook,
    Work,
    normalize_request,
    plan_signature,
)
from bookexp.config import FIXTURES

ORIGIN = {"source": "preset", "label": "판교아지트", "lat": 37.3957, "lng": 127.1105}
NOW = datetime(2026, 12, 16, 9, 3, 20, tzinfo=KST)


def raw_request(**kw):
    base = {"books": [{"title": "구름빵"}], "origin": ORIGIN, "date": "2026-12-16"}
    base.update(kw)
    return base


# ── models ──────────────────────────────────────────────────────────


def test_defaults_and_depart_today_rounds_up():
    r = normalize_request(raw_request(), NOW)
    assert r.depart_at == "09:10"
    assert (r.radius_km, r.max_libraries, r.max_travel_min, r.cards) == (3.0, 2, 40, 1)
    assert r.transport == ["walk", "transit"]


def test_depart_other_day_defaults_to_10():
    r = normalize_request(raw_request(date="2026-12-18"), NOW)
    assert r.depart_at == "10:00"


def test_depart_exact_ten_minutes_not_rounded():
    r = normalize_request(raw_request(), datetime(2026, 12, 16, 9, 10, tzinfo=KST))
    assert r.depart_at == "09:10"


def test_date_range_checked():
    with pytest.raises(ValueError):
        normalize_request(raw_request(date="2026-12-15"), NOW)
    with pytest.raises(ValueError):
        normalize_request(raw_request(date="2027-01-16"), NOW)


def test_request_validation():
    with pytest.raises(ValidationError):
        BookRequest.model_validate(raw_request(depart_at="25:00", date=date(2026, 12, 16)))
    with pytest.raises(ValidationError):
        BookRequest.model_validate(raw_request(depart_at="10:00", radius_km=11))
    with pytest.raises(ValidationError):
        BookRequest.model_validate(raw_request(depart_at="10:00", books=[{"title": f"책{i}"} for i in range(9)]))
    with pytest.raises(ValidationError):
        BookRequest.model_validate(raw_request(depart_at="10:00", finish_by="09:00"))
    with pytest.raises(ValidationError):
        BookRequest.model_validate(raw_request(depart_at="10:00", books=[{"title": "x", "edition_policy": "exact"}]))


def test_request_canonical_order():
    r = BookRequest.model_validate(
        raw_request(
            depart_at="10:00",
            transport=["transit", "walk", "transit"],
            constraints=[
                {"type": "must_visit", "library_id": "sn-pg"},
                {"type": "exclude", "library_id": "sn-sh"},
                {"type": "must_visit", "library_id": "sn-pg"},
            ],
        )
    )
    assert r.transport == ["walk", "transit"]
    assert [(c.type, c.library_id) for c in r.constraints] == [("exclude", "sn-sh"), ("must_visit", "sn-pg")]


def test_library_loads_master_rows():
    rows = json.loads((FIXTURES / "library_master.mock.json").read_text(encoding="utf-8"))
    libs = [Library.model_validate(r) for r in rows]
    assert len(libs) == 19
    pg = next(lb for lb in libs if lb.id == "sn-pg")
    assert pg.hours.weekday == "07:00-23:00" and pg.in_scope and pg.d4l_code == "MOCK_sn-pg"
    assert next(lb for lb in libs if lb.id == "sn-cpg").is_children
    assert not pg.is_children


def test_work_id_and_signature_stable():
    assert Work.make_id("구름빵", "백희나") == Work.make_id("구름빵", "백희나")
    v = [Visit(library_id="sn-pg", library_name="판교도서관", arrive_at="10:30", mode="walk", leg_min=30,
               books=[VisitBook(work_id="w-1", isbn="9790000000011")])]
    assert plan_signature(v) == plan_signature([x.model_copy(deep=True) for x in v])
    assert len(plan_signature(v)) == 12


# ── d4l ─────────────────────────────────────────────────────────────


def test_canonical_key():
    assert canonical_key({"title": "구름빵", "authKey": "k", "format": "json", "pageSize": 5}) == "title=구름빵"
    assert canonical_key({"region": "MOCK", "isbn": "9790000000011"}) == "isbn=9790000000011&region=MOCK"


def test_fixture_client():
    c = FixtureD4LClient()
    resp = c.get("srchBooks", {"title": "구름빵", "pageSize": "10"})
    assert resp["response"]["docs"]
    held = c.get("bookExist", {"isbn13": "9790000000011", "libCode": "MOCK_sn-pg"})
    assert held["response"]["result"] == {"hasBook": "Y", "loanAvailable": "Y"}
    none = c.get("bookExist", {"isbn13": "9790000000011", "libCode": "MOCK_sn-bd"})
    assert none["response"]["result"] == {"hasBook": "N", "loanAvailable": "N"}
    with pytest.raises(FixtureMissing):
        c.get("srchBooks", {"title": "없는 책"})


def test_cache_same_day_zero_calls(tmp_path):
    inner = FixtureD4LClient()
    day1 = CachedD4LClient(inner, cache_dir=tmp_path, clock=lambda: NOW)
    p = {"isbn": "9790000000011", "region": "MOCK"}
    first = day1.get("libSrchByBook", p)
    assert day1.total_calls_today() == 1
    again = CachedD4LClient(inner, cache_dir=tmp_path, clock=lambda: NOW).get("libSrchByBook", p)
    assert again == first
    assert len(inner.requests) == 1 and day1.total_calls_today() == 1
    assert day1.as_of() == date(2026, 12, 15)
    # 다음 날: 소장 도서관(libSrchByBook)은 7일 캐시라 부르지 않고(D35), 대출 가능(bookExist)은 날마다 새로 부른다
    day2 = CachedD4LClient(inner, cache_dir=tmp_path, clock=lambda: datetime(2026, 12, 17, 8, tzinfo=KST))
    assert day2.get("libSrchByBook", p) == first
    assert len(inner.requests) == 1 and day2.total_calls_today() == 0
    e = {"isbn13": "9790000000011", "libCode": "MOCK_sn-pg"}
    day1.get("bookExist", e)
    day2.get("bookExist", e)
    assert len(inner.requests) == 3 and day2.total_calls_today() == 1


def test_cache_does_not_store_errors(tmp_path):
    class ErrInner:
        n = 0

        def get(self, endpoint, params):
            self.n += 1
            return {"response": {"error": "API 활성화 상태가아닙니다."}}

    inner = ErrInner()
    c = CachedD4LClient(inner, cache_dir=tmp_path, clock=lambda: NOW)
    c.get("libSrch", {"region": "31"})
    c.get("libSrch", {"region": "31"})
    assert inner.n == 2


def test_cache_hard_limit(tmp_path):
    c = CachedD4LClient(FixtureD4LClient(), cache_dir=tmp_path, clock=lambda: NOW, hard_limit=1)
    c.get("bookExist", {"isbn13": "9790000000011", "libCode": "MOCK_sn-pg"})
    with pytest.raises(D4LError):
        c.get("bookExist", {"isbn13": "9790000000012", "libCode": "MOCK_sn-pg"})


def test_live_client_masks_key_and_raises_on_error():
    secret = "SECRET-KEY-123456"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["authKey"] == secret and request.url.params["format"] == "json"
        return httpx.Response(200, json={"response": {"error": f"bad key {secret}"}})

    c = LiveD4LClient(secret, transport=httpx.MockTransport(handler))
    with pytest.raises(D4LError) as e:
        c.get("libSrch", {"region": "31"})
    assert secret not in str(e.value) and "***" in str(e.value)


def test_live_client_http_error_masked():
    secret = "SECRET-KEY-654321"

    def handler(request):
        return httpx.Response(500, text="boom")

    c = LiveD4LClient(secret, transport=httpx.MockTransport(handler))
    with pytest.raises(D4LError) as e:
        c.get("srchBooks", {"title": "x"})
    assert secret not in str(e.value)


def test_make_client_modes(tmp_path):
    c = make_client("fixture", cache_dir=tmp_path, clock=lambda: NOW)
    assert isinstance(c.inner, FixtureD4LClient)
    with pytest.raises(ValueError):
        make_client("mock", cache_dir=tmp_path)


def test_http_logs_never_contain_key(caplog):
    """httpx INFO 로그가 요청 URL(authKey 포함)을 찍지 않는다."""
    import logging

    import bookexp  # noqa: F401  (패키지 초기화에서 httpx 로그를 WARNING으로)

    secret = "SECRET-KEY-LOGCHECK-987"
    caplog.set_level(logging.INFO)
    c = LiveD4LClient(secret, transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"response": {"docs": []}})))
    c.get("srchBooks", {"title": "x"})
    assert secret not in caplog.text


def test_visit_order_validation():
    from datetime import datetime as _dt

    from bookexp.models import KST as _KST, normalize_request

    now = _dt(2026, 12, 16, 8, 0, tzinfo=_KST)
    base = {"books": [{"title": "구름빵"}], "origin": {"source": "preset", "label": "x", "lat": 37.4, "lng": 127.1},
            "date": "2026-12-16", "depart_at": "10:00"}
    req = normalize_request({**base, "visit_order": ["sn-ct", "sn-pg"], "transport": ["car", "bike"]}, now)
    assert req.visit_order == ["sn-ct", "sn-pg"] and req.transport == ["bike", "car"]
    for bad in ({"visit_order": ["sn-ct", "sn-ct"]}, {"visit_order": ["a", "b", "c"]},
                {"visit_order": ["sn-ct"], "constraints": [{"type": "exclude", "library_id": "sn-ct"}]},
                {"transport": ["plane"]}):
        with pytest.raises(ValueError):
            normalize_request({**base, **bad}, now)
