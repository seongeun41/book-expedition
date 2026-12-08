"""T04 정기 휴관 규칙 파서 테스트."""
import json
import pathlib
from datetime import date

import pytest

from bookexp.closures.rules import (
    is_regular_closed,
    parse_rule,
    regular_closure_reasons,
)

ROOT = pathlib.Path(__file__).resolve().parent.parent
STD_SEONGNAM = ROOT / "data" / "processed" / "std_seongnam.json"

PANGYO_RULE = "둘째 주 금+넷째 주 금+1월1일+설 연휴+추석 연휴"


def lib(rule, **hours):
    return {"regular_rule": rule, "hours": {"weekday": "09:00-18:00", **hours}}


# ── 파싱 ────────────────────────────────────────────────────────────


def test_parse_pangyo_style():
    r = parse_rule(PANGYO_RULE)
    assert r.fully_parsed
    assert r.nth == {(2, 4), (4, 4)}
    assert r.fixed == {(1, 1)}
    assert r.seollal and r.chuseok
    assert not r.public_holidays and not r.weekly


def test_parse_monday_and_public_holidays():
    r = parse_rule("월+법정공휴일")
    assert r.fully_parsed
    assert r.weekly == {0}
    assert r.public_holidays


@pytest.mark.parametrize(
    "raw, weekly",
    [
        ("매주월요일", {0}),
        ("매주 월요일", {0}),
        ("매주 월요일 휴관", {0}),
        ("월요일, 일요일", {0, 6}),
        ("월·화", {0, 1}),
    ],
)
def test_parse_weekly(raw, weekly):
    r = parse_rule(raw)
    assert r.fully_parsed, r.unknown
    assert r.weekly == weekly


@pytest.mark.parametrize(
    "raw, nth",
    [
        ("첫째 주 월+셋째 주 월", {(1, 0), (3, 0)}),
        ("둘째·넷째 금요일", {(2, 4), (4, 4)}),
        ("매월 첫째, 셋째 주 월요일", {(1, 0), (3, 0)}),
        ("2, 4째주 일요일", {(2, 6), (4, 6)}),
        ("마지막 주 수요일", {(-1, 2)}),
    ],
)
def test_parse_nth(raw, nth):
    r = parse_rule(raw)
    assert r.fully_parsed, r.unknown
    assert r.nth == nth


@pytest.mark.parametrize("raw", ["신정", "1월1일", "1월 1일"])
def test_parse_new_year(raw):
    r = parse_rule(raw)
    assert r.fully_parsed and r.fixed == {(1, 1)}


@pytest.mark.parametrize("raw", ["설·추석 연휴", "설날 및 추석연휴", "명절 연휴"])
def test_parse_seollal_chuseok(raw):
    r = parse_rule(raw)
    assert r.fully_parsed, r.unknown
    assert r.seollal and r.chuseok


def test_unknown_piece_is_reported():
    r = parse_rule("월+도서관장이 정하는 날")
    assert r.weekly == {0}
    assert r.unknown == ("도서관장이정하는날",)
    assert not r.fully_parsed


def test_ordinal_without_weekday_is_unknown():
    assert not parse_rule("둘째").fully_parsed


def test_empty_rule():
    r = parse_rule("")
    assert r.fully_parsed and not r.weekly and not r.nth
    assert parse_rule(None).fully_parsed


# ── 날짜 판정 ───────────────────────────────────────────────────────


def test_pangyo_december_2026():
    """판교도서관 12월 공지: 12/11·12/25 전체휴관 (둘째·넷째 금요일)."""
    pg = lib(PANGYO_RULE)
    assert is_regular_closed(pg, date(2026, 12, 11))
    assert is_regular_closed(pg, date(2026, 12, 25))
    # 12/4·12/18 금요일은 정기 휴관이 아니다 (자료실 휴실은 공지로만 알 수 있음 → T16)
    assert not is_regular_closed(pg, date(2026, 12, 4))
    assert not is_regular_closed(pg, date(2026, 12, 18))
    assert not is_regular_closed(pg, date(2026, 12, 7))


def test_pangyo_holidays():
    pg = lib(PANGYO_RULE)
    assert is_regular_closed(pg, date(2027, 1, 1))  # 1월1일
    for d in (date(2026, 2, 16), date(2026, 2, 17), date(2026, 2, 18)):
        assert is_regular_closed(pg, d)  # 설 연휴
    assert is_regular_closed(pg, date(2027, 2, 9))  # 설 대체공휴일
    for d in (date(2026, 9, 24), date(2026, 9, 25), date(2026, 9, 26)):
        assert is_regular_closed(pg, d)  # 추석 연휴
    # 법정공휴일 휴관이 아닌 도서관: 어린이날(화)은 연다
    assert not is_regular_closed(pg, date(2026, 5, 5))


def test_monday_and_public_holidays():
    lb = lib("월+법정공휴일")
    assert is_regular_closed(lb, date(2026, 12, 7))  # 월
    assert not is_regular_closed(lb, date(2026, 12, 8))  # 화
    assert is_regular_closed(lb, date(2026, 5, 5))  # 어린이날(화)
    assert is_regular_closed(lb, date(2026, 10, 9))  # 한글날(금)
    reasons = regular_closure_reasons(lb, date(2026, 12, 25))
    assert reasons == ["법정공휴일 휴관(기독탄신일)"]


def test_last_week():
    lb = lib("마지막 주 수요일")
    assert is_regular_closed(lb, date(2026, 12, 30))
    assert not is_regular_closed(lb, date(2026, 12, 23))
    assert is_regular_closed(lb, date(2026, 9, 30))


def test_fifth_week_only_when_exists():
    lb = lib("다섯째 주 화요일")
    assert is_regular_closed(lb, date(2026, 12, 29))  # 12월 다섯째 화요일
    assert not is_regular_closed(lb, date(2026, 11, 24))  # 11월 넷째 화요일


def test_saturday_closed_by_hours():
    """토요일 운영시간 00:00~00:00 → 토요일 휴관."""
    lb = lib("월", sat="closed")
    assert is_regular_closed(lb, date(2026, 12, 5))
    assert regular_closure_reasons(lb, date(2026, 12, 5)) == [
        "토요일 휴관(토요일 운영시간 00:00~00:00)"
    ]
    assert not is_regular_closed(lib("월", sat="09:00-17:00"), date(2026, 12, 5))


def test_holiday_closed_by_hours():
    lb = lib("월", holiday="closed")
    assert is_regular_closed(lb, date(2026, 10, 9))  # 한글날
    assert not is_regular_closed(lb, date(2026, 10, 8))


def test_object_library_is_accepted():
    class Lib:
        regular_rule = "월"
        hours = {"sat": "closed"}

    assert is_regular_closed(Lib(), date(2026, 12, 7))
    assert is_regular_closed(Lib(), date(2026, 12, 5))


def test_deterministic():
    pg = lib(PANGYO_RULE)
    days = [date(2026, 12, d) for d in range(1, 32)]
    first = [regular_closure_reasons(pg, d) for d in days]
    for _ in range(5):
        assert [regular_closure_reasons(pg, d) for d in days] == first


# ── 성남 표준데이터 전수 ────────────────────────────────────────────

# 2026-12-01에 받은 전국도서관표준데이터의 성남 휴관일 문자열 14종 전부 (공공 19 + 작은 21 = 40행)
SEONGNAM_RULES = {
    "둘째 주 금+넷째 주 금+1월1일+설 연휴+추석 연휴": ({(2, 4), (4, 4)}, set(), False, True),
    "둘째 주 금+넷째 주 금+설 연휴+추석 연휴+신정": ({(2, 4), (4, 4)}, set(), False, True),
    "둘째 주 금+넷째 주 금+신정+설 연휴+추석 연휴": ({(2, 4), (4, 4)}, set(), False, True),
    "둘째 주 월+넷째 주 월+1월1일+설 연휴+추석 연휴": ({(2, 0), (4, 0)}, set(), False, True),
    "둘째 주 월+넷째 주 월+신정+설 연휴+추석 연휴": ({(2, 0), (4, 0)}, set(), False, True),
    "매주월요일": (set(), {0}, False, False),
    "월+법정공휴일": (set(), {0}, True, False),
    "월+법정공휴일+설 연휴+추석 연휴+신정": (set(), {0}, True, True),
    "일+공휴일": (set(), {6}, True, False),
    "일+월+공휴일": (set(), {0, 6}, True, False),
    "첫째 주 금+셋째 주 금+신정+설 연휴+추석 연휴": ({(1, 4), (3, 4)}, set(), False, True),
    "첫째 주 월+셋째 주 월+1월1일+설 연휴+추석 연휴": ({(1, 0), (3, 0)}, set(), False, True),
    "첫째 주 월+셋째 주 월+신정+설 연휴+추석 연휴": ({(1, 0), (3, 0)}, set(), False, True),
    "토+일+공휴일": (set(), {5, 6}, True, False),
}


@pytest.mark.parametrize("raw", sorted(SEONGNAM_RULES))
def test_seongnam_rule_strings(raw):
    nth, weekly, public, holiday_seasons = SEONGNAM_RULES[raw]
    r = parse_rule(raw)
    assert r.fully_parsed, r.unknown
    assert r.nth == nth
    assert r.weekly == weekly
    assert r.public_holidays is public
    assert r.seollal is holiday_seasons and r.chuseok is holiday_seasons
    assert r.fixed == ({(1, 1)} if holiday_seasons else set())


def test_small_library_sunday_and_holidays():
    """작은도서관 '일+공휴일', 토요일 10:00~18:00 운영, 공휴일 00:00~00:00."""
    lb = lib("일+공휴일", sat="10:00-18:00", holiday="closed")
    assert is_regular_closed(lb, date(2026, 12, 6))  # 일
    assert not is_regular_closed(lb, date(2026, 12, 5))  # 토
    assert regular_closure_reasons(lb, date(2026, 12, 25)) == ["법정공휴일 휴관(기독탄신일)"]


def _seongnam_rows():
    if not STD_SEONGNAM.exists():
        return []
    return json.loads(STD_SEONGNAM.read_text(encoding="utf-8"))


@pytest.mark.skipif(not STD_SEONGNAM.exists(), reason="T02 산출물 없음")
def test_all_seongnam_rules_parse():
    rows = _seongnam_rows()
    assert rows
    failed = {
        r["id"]: (r["regular_rule"], parse_rule(r["regular_rule"]).unknown)
        for r in rows
        if not parse_rule(r["regular_rule"]).fully_parsed
    }
    assert not failed, failed


# ── 경기도 표준데이터 전수 (2026-12-08, 공공 305행·고유 문자열 81개) ─────

STD_GYEONGGI = ROOT / "data" / "processed" / "std_gyeonggi.json"

# 경기 문자열 중 성남에 없던 모양 → (weekly, nth, fixed, public, seollal·chuseok, 대체, 선거, 명절 주말)
GYEONGGI_RULES = {
    "월+국가지정공휴일": ({0}, set(), set(), True, False, False, False, False),
    "월(1+3주째)+국가지정공휴일": (set(), {(1, 0), (3, 0)}, set(), True, False, False, False, False),
    "1)매주금요일 2)국가지정공휴일": ({4}, set(), set(), True, False, False, False, False),
    "금+일요일을 제외한 법정공휴일": ({4}, set(), set(), True, False, False, False, False),
    "금+국가지정공휴일(일요일제외, 단 일요일이 다른 법정공휴일과 겹치는 경우에는 휴관함)":
        ({4}, set(), set(), True, False, False, False, False),
    "월+국가지정 공휴일(일요일은 개관하되, 일요일과 다른 공휴일이겹치는 경우에는 휴관)":
        ({0}, set(), set(), True, False, False, False, False),
    "매주 월,신정,설,추석연휴 및 대체공휴일": ({0}, set(), {(1, 1)}, False, True, True, False, False),
    "1월 1일+설 연휴+선거일+추석연휴": (set(), set(), {(1, 1)}, False, True, False, True, False),
    "둘째·넷째 금요일+1월 1일+설날·추석 연휴(대체공휴일 포함)":
        (set(), {(2, 4), (4, 4)}, {(1, 1)}, False, True, False, False, False),
    "첫째 주 월+셋째 주 월+1월 1일+설 연휴+추석 연휴+명절 연휴와 이어지는 토·일+임시 휴관일(특별한 사유)":
        (set(), {(1, 0), (3, 0)}, {(1, 1)}, False, True, False, False, True),
}


@pytest.mark.parametrize("raw", sorted(GYEONGGI_RULES))
def test_gyeonggi_rule_strings(raw):
    weekly, nth, fixed, public, seasons, sub, elect, fest = GYEONGGI_RULES[raw]
    r = parse_rule(raw)
    assert r.fully_parsed, r.unknown
    assert (r.weekly, r.nth, r.fixed) == (weekly, nth, fixed)
    assert r.public_holidays is public and r.seollal is seasons and r.chuseok is seasons
    assert (r.substitute_holidays, r.elections, r.festival_weekends) == (sub, elect, fest)


def test_festival_weekend_is_not_every_sunday():
    """'명절 연휴와 이어지는 토·일'의 '일'을 매주 일요일로 읽지 않는다."""
    lb = lib("첫째 주 월+셋째 주 월+1월 1일+설 연휴+추석 연휴+명절 연휴와 이어지는 토·일")
    assert not is_regular_closed(lb, date(2026, 12, 20))  # 평범한 일요일
    assert regular_closure_reasons(lb, date(2026, 9, 27)) == ["명절 연휴와 이어지는 주말 휴관"]  # 추석(금·토) 다음 일
    assert regular_closure_reasons(lb, date(2026, 2, 14)) == ["명절 연휴와 이어지는 주말 휴관"]  # 설(월~수) 앞 토
    assert regular_closure_reasons(lb, date(2026, 9, 26)) == ["추석 연휴 휴관"]


def test_substitute_and_election_days():
    sub = lib("매주 월,신정,설,추석연휴 및 대체공휴일")
    assert regular_closure_reasons(sub, date(2026, 8, 17)) == ["매주 월요일 휴관", "대체공휴일 휴관(광복절 대체 휴일)"]
    assert not is_regular_closed(sub, date(2026, 8, 15))  # 광복절 당일은 휴관 목록에 없음
    elect = lib("1월 1일+설 연휴+선거일+추석연휴")
    assert regular_closure_reasons(elect, date(2026, 6, 3)) == ["선거일 휴관(지방선거일)"]


def test_unknown_piece_kept_for_warning():
    r = parse_rule("매월 첫 번째, 세 번째 월요일, 일요일을 제외한 법정공휴일, 재단창립기념일")
    assert r.unknown == ("재단창립기념일",)
    assert r.nth == {(1, 0), (3, 0)} and r.public_holidays


@pytest.mark.skipif(not STD_GYEONGGI.exists(), reason="std_gyeonggi.json 없음")
def test_all_gyeonggi_rules_parse_except_foundation_day():
    rows = json.loads(STD_GYEONGGI.read_text(encoding="utf-8"))
    assert len(rows) > 300
    unknown = {piece for r in rows for piece in parse_rule(r["regular_rule"]).unknown}
    assert unknown == {"재단창립기념일"}  # 날짜를 알 수 없음 → resolver가 경고 (화성시 15곳)
