"""T07: 소장 어댑터 (holdings.py, D15 '호출 절차') — 목업 기준."""
import json
from datetime import date, datetime

import pytest

from bookexp import holdings
from bookexp.books import resolve_books
from bookexp.config import FIXTURES
from bookexp.d4l import CachedD4LClient, D4LError, FixtureD4LClient
from bookexp.holdings import HoldingsResult, lookup_holdings, parse_book_exist, parse_lib_codes, region_params
from bookexp.models import KST, BookQuery, Library

AZIT = (37.3957, 127.1105)  # 판교아지트 근사 좌표
NOW = datetime(2026, 12, 16, 9, 0, tzinfo=KST)
REGION = {"region": "MOCK"}
TITLES = ["구름빵", "어린 왕자", "아몬드", "긴긴밤", "불편한 편의점"]


def isbn(suffix: str) -> str:
    return "97900000000" + suffix


# D15 소장 행렬 (작품의 첫 ISBN 기준, 012는 판교만). (도서관, ISBN) → (소장, 대출 가능)
MATRIX = {
    ("sn-cpg", isbn("11")): (True, True),
    ("sn-pg", isbn("11")): (True, True),
    ("sn-pg", isbn("12")): (True, True),
    ("sn-pg", isbn("21")): (True, True),
    ("sn-ct", isbn("21")): (True, False),
    ("sn-sh", isbn("21")): (True, True),
    ("sn-pg", isbn("31")): (True, True),
    ("sn-ct", isbn("31")): (True, True),
    ("sn-cpg", isbn("41")): (True, True),
    ("sn-ct", isbn("41")): (True, True),
    ("sn-uj", isbn("41")): (True, True),
    ("sn-pg", isbn("51")): (True, False),
    ("sn-uj", isbn("51")): (True, True),
}


@pytest.fixture(scope="module")
def libraries():
    rows = json.loads((FIXTURES / "library_master.mock.json").read_text(encoding="utf-8"))
    return [Library.model_validate(r) for r in rows]


@pytest.fixture(scope="module")
def works():
    r = resolve_books(FixtureD4LClient(), [BookQuery(title=t) for t in TITLES])
    assert not r.disambiguation and not r.unresolved
    return r.works


def as_matrix(result: HoldingsResult):
    return {(a.library_id, a.isbn): (a.has_book, a.loan_available) for a in result.availability}


def cached(tmp_path, inner=None, now=NOW):
    inner = inner or FixtureD4LClient()
    return CachedD4LClient(inner, cache_dir=tmp_path, clock=lambda: now), inner


def test_radius_3km_excludes_unjung(tmp_path, works, libraries):
    client, inner = cached(tmp_path)
    r = lookup_holdings(client, works, libraries, AZIT, 3.0, REGION)
    assert as_matrix(r) == {k: v for k, v in MATRIX.items() if k[0] != "sn-uj"}
    assert {a.library_id for a in r.availability} == {"sn-cpg", "sn-pg", "sn-ct", "sn-sh"}
    assert [(a.library_id, a.isbn) for a in r.availability] == sorted(as_matrix(r))
    assert r.as_of == date(2026, 12, 15) and all(a.as_of == r.as_of for a in r.availability)
    # 고유 ISBN 8개(011·012·021·022·023·031·041·051)마다 libSrchByBook 1건 + 범위 안 소장처 bookExist 11건
    assert r.calls_today == 8 + 11
    assert [e for e, _ in inner.requests].count("libSrchByBook") == 8
    assert ("bookExist", f"isbn13={isbn('41')}&libCode=MOCK_sn-uj") not in inner.requests


def test_radius_5km_includes_unjung_and_matches_matrix(tmp_path, works, libraries):
    client, _ = cached(tmp_path)
    r = lookup_holdings(client, works, libraries, AZIT, 5.0, REGION)
    assert as_matrix(r) == MATRIX


def test_same_day_rerun_makes_zero_calls(tmp_path, works, libraries):
    client, inner = cached(tmp_path)
    first = lookup_holdings(client, works, libraries, AZIT, 3.0, REGION)
    n = len(inner.requests)
    again_client, _ = cached(tmp_path, inner)  # 새 프로세스처럼 새 클라이언트, 같은 캐시 폴더
    again = lookup_holdings(again_client, works, libraries, AZIT, 3.0, REGION)
    assert len(inner.requests) == n  # 같은 날 재실행은 호출 0건
    assert again == first and again.calls_today == first.calls_today
    # 반경을 넓히면 새 도서관(운중)의 bookExist만 더 부른다
    wider = lookup_holdings(again_client, works, libraries, AZIT, 5.0, REGION)
    assert [e for e, _ in inner.requests[n:]] == ["bookExist", "bookExist"]
    assert wider.calls_today == first.calls_today + 2


def test_next_day_calls_again(tmp_path, works, libraries):
    client, inner = cached(tmp_path)
    lookup_holdings(client, works, libraries, AZIT, 3.0, REGION)
    n = len(inner.requests)
    n_exist = sum(1 for ep, _ in inner.requests if ep == "bookExist")
    tomorrow, _ = cached(tmp_path, inner, datetime(2026, 12, 17, 8, 0, tzinfo=KST))
    r = lookup_holdings(tomorrow, works, libraries, AZIT, 3.0, REGION)
    # 다음 날: 대출 가능(bookExist)만 새로 부르고, 소장 도서관 조회는 7일 캐시 (D35)
    assert len(inner.requests) == n + n_exist and r.calls_today == n_exist and r.as_of == date(2026, 12, 16)
    assert all(ep == "bookExist" for ep, _ in inner.requests[n:])


def test_out_of_scope_and_uncoded_libraries_skipped(tmp_path, works, libraries):
    libs = [
        lb.model_copy(update={"in_scope": False}) if lb.id == "sn-pg"
        else lb.model_copy(update={"d4l_code": None}) if lb.id == "sn-ct"
        else lb
        for lb in libraries
    ]
    client, _ = cached(tmp_path)
    r = lookup_holdings(client, works, libs, AZIT, 3.0, REGION)
    assert {a.library_id for a in r.availability} == {"sn-cpg", "sn-sh"}


def test_no_library_in_range_makes_no_calls(tmp_path, works, libraries):
    client, inner = cached(tmp_path)
    r = lookup_holdings(client, works, libraries, (35.1796, 129.0756), 3.0, REGION)  # 부산
    assert r.availability == [] and r.calls_today == 0 and inner.requests == []


def test_plain_client_needs_today(works, libraries):
    inner = FixtureD4LClient()
    r = lookup_holdings(inner, works, libraries, AZIT, 3.0, REGION, today=date(2026, 12, 16))
    assert r.as_of == date(2026, 12, 15) and r.calls_today == len(inner.requests) == 19
    with pytest.raises(ValueError):
        lookup_holdings(FixtureD4LClient(), works, libraries, AZIT, 3.0, REGION)


def test_same_input_same_output(tmp_path, works, libraries):
    a = lookup_holdings(cached(tmp_path / "a")[0], works, libraries, AZIT, 5.0, REGION)
    b = lookup_holdings(cached(tmp_path / "b")[0], list(works), list(reversed(libraries)), AZIT, 5.0, REGION)
    assert a == b


def test_lenient_parsers():
    assert parse_lib_codes({"response": {"libs": [{"lib": {"libCode": 141234}}, {"libCode": "B"}, {"lib": {}}]}}) == [
        "141234",
        "B",
    ]
    assert parse_lib_codes({"response": {}}) == []
    assert parse_book_exist({"response": {"result": {"hasBook": "Y"}}}) == (True, False)
    assert parse_book_exist({"response": {"result": {"hasBook": "N", "loanAvailable": "Y"}}}) == (False, False)
    assert parse_book_exist({"response": {}}) == (False, False)
    with pytest.raises(D4LError):
        parse_book_exist({"response": {"error": "오류"}})


def test_region_params(monkeypatch):
    assert region_params("fixture") == {"region": "MOCK"}
    settings = {"D4L_REGION": "31", "D4L_DTL_REGION": "31020"}
    monkeypatch.setattr(holdings, "get_setting", lambda name, default="": settings.get(name, default))
    assert region_params("live") == {"region": "31", "dtl_region": "31020"}
    settings["D4L_DTL_REGION"] = ""
    with pytest.raises(D4LError):
        region_params("live")
    with pytest.raises(ValueError):
        region_params("mock")


def test_region_defaults_and_multiple_districts(monkeypatch):
    from bookexp.holdings import region_param_sets

    monkeypatch.setattr(holdings, "get_setting", lambda name, default="": default)
    live = region_params("live")
    codes = live["dtl_region"].split(",")
    assert live["region"] == "31" and len(codes) == 41  # 경기도 세부 지역 코드 전부 (2026-12-08 실조회 확인)
    assert {"31021", "31022", "31023", "31050", "31240", "31550", "31570"} <= set(codes) and "31020" not in codes
    sets = region_param_sets({"region": "31", "dtl_region": "31021,31022,31023"})
    assert [s["dtl_region"] for s in sets] == ["31021", "31022", "31023"]
    assert region_param_sets({"region": "MOCK"}) == [{"region": "MOCK"}]


def test_lookup_merges_district_codes():
    from bookexp.models import Library

    calls = []

    class Fake:
        def get(self, endpoint, params):
            calls.append((endpoint, dict(params)))
            if endpoint == "libSrchByBook":
                code = {"31021": "A", "31023": "B"}.get(params.get("dtl_region"))
                libs = [{"lib": {"libCode": code}}] if code else []
                return {"response": {"numFound": len(libs), "libs": libs}}
            return {"response": {"result": {"hasBook": "Y", "loanAvailable": "Y"}}}

        def as_of(self):
            from datetime import date
            return date(2026, 12, 15)

    libs = [Library(id=i, std_name=i, std_type="공공도서관", region="r", lat=37.39, lng=127.11, d4l_code=c,
                    address=addr, in_scope=True)
            for i, c, addr in (("sn-a", "A", "경기도 성남시 수정구 1"), ("sn-b", "B", "경기도 성남시 분당구 2"))]
    from bookexp.models import Work, WorkDisplay
    work = Work(work_id="w-1", title_norm="t", author_norm="a", isbns=["9790000000011"],
                display=WorkDisplay(title="t", author="a"))
    res = lookup_holdings(Fake(), [work], libs, (37.39, 127.11), 3.0,
                          {"region": "31", "dtl_region": "31021,31022,31023"})
    assert sorted(a.library_id for a in res.availability) == ["sn-a", "sn-b"]
    by_book = [p for e, p in calls if e == "libSrchByBook"]
    assert [p["dtl_region"] for p in by_book] == ["31021", "31023"]  # 반경 안 도서관이 있는 구만
    assert all(p["pageSize"] == holdings.LIBSRCHBYBOOK_PAGE_SIZE for p in by_book)  # 기본 10이면 잘린다


def test_region_sets_only_needed_districts():
    from bookexp.holdings import region_param_sets

    region = {"region": "31", "dtl_region": "31021,31022,31023"}
    sets = region_param_sets(region, ["경기도 성남시 분당구 판교로 546", "경기도 성남시 분당구 불정로 110"])
    assert [s["dtl_region"] for s in sets] == ["31023"]
    # 지역을 모르는 도서관이 있으면 세부 지역 없이 시도 전체로 한 번 (코드 41개를 다 부르지 않는다)
    assert region_param_sets(region, ["주소 모름"]) == [{"region": "31"}]
    assert region_param_sets(region, ["경기도 성남시 분당구 판교로 546", "주소 모름"]) == [
        {"region": "31", "dtl_region": "31023"}, {"region": "31"}]
    # 등록 코드(마스터 d4l_dtl_region)가 주소보다 먼저: 주소는 수정구지만 분당구로 등록된 고등도서관
    assert [s["dtl_region"] for s in region_param_sets(region, codes=["31023"])] == ["31023"]


def test_district_code_and_library_district():
    from bookexp.holdings import district_code, library_district
    from bookexp.models import Library

    assert district_code("경기도 성남시 분당구 판교로 546") == "31023"
    assert district_code("경기도 수원시 영통구 청명로 151") == "31014"
    assert district_code("경기도 화성시 동탄구 동탄대로 1") == "31240"  # 정보나루는 화성을 시 코드로
    assert district_code("경기도 가평군 가평읍 문화로 187") == "31570"
    assert district_code("경기도 양평군 양평읍 1") is None and district_code("") is None
    gd = Library(id="sn-gd", std_name="고등도서관", std_type="공공도서관", region="경기도 성남시", lat=0, lng=0,
                 address="경기도 성남시 수정구 대왕판교로 985", d4l_dtl_region="31023")
    assert library_district(gd) == "31023"
    assert library_district(gd.model_copy(update={"d4l_dtl_region": None})) == "31021"
