"""T16 휴관 통합 판정 테스트 (D11·D14)."""
from datetime import date

import pytest

from bookexp.closures.resolver import (
    WARN_LOAN_HOURS,
    WARN_NO_NOTICE_SOURCE,
    WARN_REGULAR_ONLY,
    WARN_ROOMS_REST_UNKNOWN,
    RegularOnlyResolver,
    Resolver,
    load_closures,
)
from bookexp.config import FIXTURES
from bookexp.models import ClosureEvent, Hours, Library
from mockdata import libraries

LIBS = {lb.id: lb for lb in libraries()}
EVENTS, COVERAGE = load_closures([FIXTURES / "closures" / "pg_2026-12.json"])


def ev(lib_id, day, scope="rooms", type_="temporary", **kw):
    return ClosureEvent(library_id=lib_id, date=day, scope=scope, type=type_, **kw)


def test_load_fixture_events():
    assert len(EVENTS) == 4
    assert COVERAGE == {("sn-pg", "2026-12")}


def test_pangyo_friday_rooms_closed_by_notice():
    """핵심 장면: 12/18(금) 표준데이터로는 개관, 공지로는 자료실 휴실."""
    pg = LIBS["sn-pg"]
    st = RegularOnlyResolver().status(pg, date(2026, 12, 18))
    assert st.borrowable  # 정기 규칙만 보면 열려 있다
    st = Resolver(EVENTS, COVERAGE).status(pg, date(2026, 12, 18))
    assert not st.borrowable and st.loan_window is None
    assert st.reasons == ["자료실 휴실(공지)"]
    assert st.source_urls == ["https://www.snlib.go.kr/pg/menu/10551/bbs/20001/bbsPostList.do"]


def test_pangyo_open_day_window_and_warning():
    st = Resolver(EVENTS, COVERAGE).status(LIBS["sn-pg"], date(2026, 12, 16))
    assert st.borrowable and st.loan_window == ("09:00", "18:00")
    assert WARN_LOAN_HOURS in st.warnings


def test_regular_closure_seohyeon():
    st = Resolver(EVENTS, COVERAGE).status(LIBS["sn-sh"], date(2026, 12, 18))
    assert not st.borrowable
    assert st.reasons == ["정기 휴관: 셋째 주 금요일 휴관"]
    assert "12월 휴관안내 미확인, 정기 규칙만 적용" in st.warnings


def test_regular_only_warns():
    st = RegularOnlyResolver().status(LIBS["sn-ct"], date(2026, 12, 16))
    assert WARN_REGULAR_ONLY in st.warnings


def test_education_library_not_covered():
    edu = next(lb for lb in LIBS.values() if not lb.notice_coverage)
    st = Resolver(EVENTS, COVERAGE).status(edu, date(2026, 12, 16))
    assert WARN_NO_NOTICE_SOURCE in st.warnings


def test_special_service_overrides_regular():
    d = date(2026, 12, 11)  # 판교 둘째 금 정기 휴관
    special = ev("sn-pg", d, scope="all", type_="special_service", note="특별 개관", source_url="u")
    st = Resolver([special], COVERAGE).status(LIBS["sn-pg"], d)
    assert st.borrowable and "정기 휴관일이지만 공지에 따라 특별 운영" in st.warnings


def test_children_room_only_closes_children_library():
    d = date(2026, 12, 16)
    events = [ev("sn-cpg", d, scope="children_room"), ev("sn-pg", d, scope="children_room")]
    r = Resolver(events, {("sn-cpg", "2026-12"), ("sn-pg", "2026-12")})
    assert not r.status(LIBS["sn-cpg"], d).borrowable
    st = r.status(LIBS["sn-pg"], d)
    assert st.borrowable and any("어린이실" in w for w in st.warnings)


def test_low_confidence_is_warning_only():
    d = date(2026, 12, 16)
    st = Resolver([ev("sn-ct", d, confidence=0.5)], {("sn-ct", "2026-12")}).status(LIBS["sn-ct"], d)
    assert st.borrowable and any("확실하지 않은 공지" in w for w in st.warnings)


def test_short_hours_narrows_window():
    d = date(2026, 12, 16)
    short = ev("sn-ct", d, scope="all", type_="short_hours", hours="09:00-13:00", note="시설 점검")
    st = Resolver([short], {("sn-ct", "2026-12")}).status(LIBS["sn-ct"], d)
    assert st.borrowable and st.loan_window == ("09:00", "13:00")


def test_loan_hours_used_when_known():
    pg = LIBS["sn-pg"].model_copy(update={"loan_hours": Hours(weekday="09:00-20:00", sat="09:00-17:00",
                                                             holiday="closed")})
    r = Resolver([], {("sn-pg", "2026-12")})
    st = r.status(pg, date(2026, 12, 16))
    assert st.loan_window == ("09:00", "20:00") and WARN_LOAN_HOURS not in st.warnings
    assert r.status(pg, date(2026, 12, 19)).loan_window == ("09:00", "17:00")
    sun = r.status(pg, date(2026, 12, 20))  # sun이 없으면 holiday 값(closed)
    assert not sun.borrowable


def test_small_library_saturday_and_partial_hours():
    small = Library(id="x", std_name="작은", std_type="작은도서관", region="경기도 성남시", lat=0, lng=0,
                    hours=Hours(weekday="09:00-17:00", sat="09:00-14:00", holiday="closed"),
                    regular_rule="일+공휴일", notice_coverage=False)
    r = Resolver()
    assert r.status(small, date(2026, 12, 19)).loan_window == ("09:00", "14:00")
    assert not r.status(small, date(2026, 12, 20)).borrowable  # 일
    assert not r.status(small, date(2026, 12, 25)).borrowable  # 성탄절


def test_deterministic():
    r = Resolver(EVENTS, COVERAGE)
    days = [date(2026, 12, d) for d in range(1, 32)]
    first = [r.status(LIBS["sn-pg"], d) for d in days]
    for _ in range(3):
        assert [r.status(LIBS["sn-pg"], d) for d in days] == first


@pytest.mark.parametrize("day, open_", [(date(2026, 12, 4), False), (date(2026, 12, 11), False),
                                        (date(2026, 12, 25), False), (date(2026, 12, 15), True)])
def test_pangyo_december(day, open_):
    assert Resolver(EVENTS, COVERAGE).status(LIBS["sn-pg"], day).borrowable is open_


def test_rooms_rest_unknown_warns_but_keeps_open():
    """D26: 정보나루로만 자료실 시간을 채운 도서관은 매주 휴실 요일을 모르니 열림 + 확인 경고."""
    sn = LIBS["sn-pg"].model_copy(update={"loan_hours": Hours(weekday="09:00-22:00", sat="09:00-18:00"),
                                          "rooms_rest_known": False})
    st = Resolver(coverage=None).status(sn, date(2026, 12, 16))
    assert st.borrowable and WARN_ROOMS_REST_UNKNOWN in st.warnings and WARN_REGULAR_ONLY in st.warnings
    assert WARN_ROOMS_REST_UNKNOWN not in Resolver(coverage=None).status(LIBS["sn-pg"], date(2026, 12, 16)).warnings


def test_official_weekly_rooms_closure_without_notices():
    """D26 핵심 장면: 공지 없이 경기데이터드림 '매주 금요일 자료실 휴관'만으로 12/18 판교 자료실 휴실."""
    pg = LIBS["sn-pg"].model_copy(update={"rooms_closed_weekdays": ["금"], "hours_source": "경기데이터드림"})
    st = Resolver(coverage=None).status(pg, date(2026, 12, 18))
    assert not st.borrowable and st.reasons == ["매주 금요일 자료실 휴실(경기데이터드림 자료실 휴관일)"]
    quiet = Resolver(coverage=None, warn_regular_only=False).status(LIBS["sn-pg"], date(2026, 12, 16))
    assert WARN_REGULAR_ONLY not in quiet.warnings
