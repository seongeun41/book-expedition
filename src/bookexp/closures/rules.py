"""정기 휴관 규칙 파서 (작업 카드 T04).

전국도서관표준데이터의 '휴관일' 문자열과 운영시간 열을 해석해서,
어떤 날짜가 그 도서관의 **정기** 휴관일인지 판단한다.
임시휴관·자료실 휴실 같은 공지 기반 정보는 `closures/resolver.py`(T16)가 덧붙인다.

- 같은 입력이면 항상 같은 결과가 나온다 (현재 시각·난수에 의존하지 않음).
- "둘째 주 금"은 그 달의 둘째 금요일이다 (판교도서관 12월 공지의 12/11·12/25 휴관과 일치).
- 공휴일은 `holidays.KR` (requirements.txt에서 버전 고정)을 쓴다.
- 경기도 공공도서관 307행(2026-12-08)으로 검증했다. 끝내 날짜로 바꿀 수 없는 조각(예: '재단창립기념일')은
  `unknown`에 남기고, resolver가 그 도서관에 "방문 전 확인" 경고를 단다 (정기 휴관 없음으로 보지 않음).
- '일요일을 제외한 법정공휴일'·'국가지정공휴일(일요일제외, …)'은 법정공휴일 전체로 본다. 보통 일요일은
  공휴일 목록에 없어 그대로 열림이고, 일요일과 겹친 공휴일까지 닫힘으로 보는 쪽이 헛걸음을 막는다.
"""
from __future__ import annotations

import re
import unicodedata
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

import holidays

WEEKDAY_NAMES = ("월", "화", "수", "목", "금", "토", "일")
_WD = "[월화수목금토일]"

# 서수: 첫째/둘째…, 첫번째/두번째…, 1째/2번째, 제1, 마지막
_ORD = (
    r"(?:첫|둘|셋|넷|다섯|\d)째"
    r"|(?:첫|두|세|네|다섯|\d)번째"
    r"|제\d|마지막|\d"
)
_ORD_VALUE = {
    "첫": 1, "둘": 2, "두": 2, "셋": 3, "세": 3, "넷": 4, "네": 4, "다섯": 5,
}

# 나누는 기호: + , 、 · ㆍ(호환/조합 아래아) • ‧ ∙ / ; 및 그리고
_SPLIT = re.compile(r"[+,，、·ㆍᆞ•‧∙/;]|및|그리고")
_FIXED_DATE = re.compile(r"^(\d{1,2})월(\d{1,2})일$")
_NTH = re.compile(rf"^(?:매월)?(?P<ords>(?:(?:{_ORD})주?)+)(?P<wd>{_WD})(?:요일)?$")
_ORD_ONLY = re.compile(rf"^(?:매월)?(?P<ords>(?:(?:{_ORD})주?)+)$")
_ORD_ITEM = re.compile(rf"({_ORD})")
_WEEKLY = re.compile(rf"^(?:매주)?(?P<wds>{_WD}+)(?:요일)?$")
_PUBLIC_HOLIDAY = re.compile(
    r"^(?:법정|관공서|국가지정)?공휴일$|^국경일$|^법정휴일$|^일요일을?제외한(?:법정|국가지정)?공휴일$")
_SUBSTITUTE = re.compile(r"^대체(?:공휴일|휴일)$")
_ELECTION = re.compile(r"^(?:각종|공직)?선거일$")
_FESTIVAL_WEEKEND = "명절연휴와이어지는주말"  # 아래 _PRE에서 '명절 연휴와 이어지는 토·일'을 이 토큰으로 바꾼다
_IGNORED = re.compile(r"^임시(?:휴관일?)?$")  # 임시 휴관은 정기 규칙이 아니다 (결과 전체에 '임시 휴관 미반영' 안내)

# 나누기 전에 고쳐 쓰기 (공백을 없앤 문자열에)
_PRE: tuple[tuple[re.Pattern, str], ...] = (
    # '월(1+3주째)' → '1주월+3주월'
    (re.compile(rf"({_WD})(?:요일)?\((\d)\+(\d)주째?\)"), r"\g<2>주\g<1>+\g<3>주\g<1>"),
    # '1)매주금요일 2)국가지정공휴일' — 번호 매기기
    (re.compile(r"(?:(?<=^)|(?<=[^0-9(]))\d\)"), "+"),
    (re.compile(r"명절(?:연휴)?(?:와|과)?이어지는토[·ㆍ,]?일(?:요일)?"), _FESTIVAL_WEEKEND),
    # 설명 괄호 (뜻이 위 규칙과 같은 것만 지운다; 모르는 괄호는 남겨 unknown으로)
    (re.compile(r"\([^()]*(?:일요일제외|일요일은개관|대체공휴일포함|특별한사유)[^()]*\)"), ""),
)
_SEOLLAL = re.compile(r"^(?:설날?|구정)(?:연휴|당일)?$")
_CHUSEOK = re.compile(r"^추석(?:연휴|당일)?$")
_HOLIDAY_SEASON = re.compile(r"^명절(?:연휴)?$")
_SUFFIX = re.compile(r"(?:정기)?휴관(?:일)?$")

# holidays.KR 영문 이름으로 설·추석을 가린다 (대체공휴일 포함)
_SEOLLAL_KEY = "Korean New Year"
_CHUSEOK_KEY = "Chuseok"


@dataclass(frozen=True)
class RegularRule:
    """휴관일 문자열 하나를 해석한 결과."""

    raw: str
    weekly: frozenset[int] = frozenset()  # 요일 번호 (월=0 … 일=6)
    nth: frozenset[tuple[int, int]] = frozenset()  # (n번째, 요일). n=-1은 마지막
    fixed: frozenset[tuple[int, int]] = frozenset()  # (월, 일)
    public_holidays: bool = False
    seollal: bool = False
    chuseok: bool = False
    substitute_holidays: bool = False  # 대체공휴일
    elections: bool = False  # 선거일 (holidays.KR의 선거일 공휴일)
    festival_weekends: bool = False  # 설·추석 연휴와 이어지는 토·일
    unknown: tuple[str, ...] = ()  # 해석하지 못한 조각

    @property
    def fully_parsed(self) -> bool:
        return not self.unknown


def _normalize(raw: str) -> str:
    s = unicodedata.normalize("NFKC", raw or "")
    return re.sub(r"\s+", "", s)


def _ord_value(token: str) -> int:
    if token == "마지막":
        return -1
    m = re.search(r"\d", token)
    if m:
        return int(m.group())
    for prefix, value in _ORD_VALUE.items():
        if token.startswith(prefix):
            return value
    raise ValueError(token)


def _ords(text: str) -> list[int]:
    return [_ord_value(t) for t in _ORD_ITEM.findall(text)]


@lru_cache(maxsize=1024)
def parse_rule(raw: str | None) -> RegularRule:
    """휴관일 문자열을 `RegularRule`로 바꾼다. 모르는 조각은 `unknown`에 남긴다."""
    raw = raw or ""
    weekly: set[int] = set()
    nth: set[tuple[int, int]] = set()
    fixed: set[tuple[int, int]] = set()
    public = seollal = chuseok = substitute = elections = festival_weekends = False
    unknown: list[str] = []
    pending: list[int] = []  # "둘째·넷째 금요일"의 '둘째'처럼 요일이 뒤 조각에 있는 서수

    text = _normalize(raw)
    for pattern, repl in _PRE:
        text = pattern.sub(repl, text)
    for piece in _SPLIT.split(text):
        tok = _SUFFIX.sub("", piece)
        if not tok:
            continue
        if tok == _FESTIVAL_WEEKEND:
            festival_weekends = True
        elif _IGNORED.match(tok):
            pass
        elif _SUBSTITUTE.match(tok):
            substitute = True
        elif _ELECTION.match(tok):
            elections = True
        elif m := _FIXED_DATE.match(tok):
            fixed.add((int(m.group(1)), int(m.group(2))))
        elif tok == "신정":
            fixed.add((1, 1))
        elif _PUBLIC_HOLIDAY.match(tok):
            public = True
        elif _SEOLLAL.match(tok):
            seollal = True
        elif _CHUSEOK.match(tok):
            chuseok = True
        elif _HOLIDAY_SEASON.match(tok):
            seollal = chuseok = True
        elif m := _NTH.match(tok):
            wd = WEEKDAY_NAMES.index(m.group("wd"))
            for n in pending + _ords(m.group("ords")):
                nth.add((n, wd))
            pending = []
        elif m := _ORD_ONLY.match(tok):
            pending.extend(_ords(m.group("ords")))
        elif m := _WEEKLY.match(tok):
            weekly.update(WEEKDAY_NAMES.index(c) for c in m.group("wds"))
        else:
            unknown.append(piece)
    if pending:
        unknown.append("(요일 없는 서수)")

    return RegularRule(
        raw=raw,
        weekly=frozenset(weekly),
        nth=frozenset(nth),
        fixed=frozenset(fixed),
        public_holidays=public,
        seollal=seollal,
        chuseok=chuseok,
        substitute_holidays=substitute,
        elections=elections,
        festival_weekends=festival_weekends,
        unknown=tuple(unknown),
    )


@lru_cache(maxsize=16)
def _kr_holidays(year: int) -> dict[date, str]:
    """{날짜: 영문 이름}. 같은 날 공휴일이 겹치면 holidays가 '; '로 이어 붙인다."""
    return dict(holidays.KR(years=year, language="en_US"))


@lru_cache(maxsize=16)
def _kr_holidays_ko(year: int) -> dict[date, str]:
    return dict(holidays.KR(years=year, language="ko"))


def holiday_name(d: date) -> str | None:
    """한국 공휴일이면 한국어 이름, 아니면 None."""
    return _kr_holidays_ko(d.year).get(d)


def _is_festival(d: date) -> bool:
    """설·추석 연휴(대체공휴일 포함)인 날."""
    en = _kr_holidays(d.year).get(d) or ""
    return _SEOLLAL_KEY in en or _CHUSEOK_KEY in en


def _festival_weekend(d: date) -> bool:
    """토·일인 `d`가 주말끼리 이어져 설·추석 연휴에 닿으면 True."""
    if d.weekday() < 5:
        return False
    for step in (-1, 1):
        x = d + timedelta(days=step)
        while x.weekday() >= 5:
            if _is_festival(x):
                return True
            x += timedelta(days=step)
        if _is_festival(x):
            return True
    return False


def _nth_matches(n: int, d: date) -> bool:
    if n == -1:
        return d.day + 7 > monthrange(d.year, d.month)[1]
    return (d.day - 1) // 7 + 1 == n


def _get(lib: Any, key: str) -> Any:
    if isinstance(lib, dict):
        return lib.get(key)
    return getattr(lib, key, None)


def _hours_closed(lib: Any, slot: str) -> bool:
    """운영시간이 `"closed"`(원본 00:00~00:00)이면 True."""
    hours = _get(lib, "hours") or {}
    value = hours.get(slot) if isinstance(hours, dict) else getattr(hours, slot, None)
    return value == "closed"


def _ord_label(n: int) -> str:
    return "마지막" if n == -1 else ("첫째", "둘째", "셋째", "넷째", "다섯째")[n - 1]


def regular_closure_reasons(lib: Any, d: date) -> list[str]:
    """`d`가 정기 휴관일이면 그 이유들(한국어)을, 아니면 빈 목록을 돌려준다.

    `lib`은 `regular_rule`(휴관일 원문)과 `hours`를 가진 dict나 객체.
    `hours`의 `sat`·`holiday`가 `"closed"`이면 토요일·공휴일 휴관으로 본다.
    """
    rule = parse_rule(_get(lib, "regular_rule"))
    wd = d.weekday()
    reasons: list[str] = []

    if wd in rule.weekly:
        reasons.append(f"매주 {WEEKDAY_NAMES[wd]}요일 휴관")
    for n, rwd in sorted(rule.nth):
        if rwd == wd and _nth_matches(n, d):
            reasons.append(f"{_ord_label(n)} 주 {WEEKDAY_NAMES[wd]}요일 휴관")
    if (d.month, d.day) in rule.fixed:
        reasons.append(f"{d.month}월 {d.day}일 휴관")

    en = _kr_holidays(d.year).get(d)
    if en:
        ko = holiday_name(d)
        if rule.public_holidays:
            reasons.append(f"법정공휴일 휴관({ko})")
        if rule.seollal and _SEOLLAL_KEY in en:
            reasons.append("설 연휴 휴관")
        if rule.chuseok and _CHUSEOK_KEY in en:
            reasons.append("추석 연휴 휴관")
        if rule.substitute_holidays and not rule.public_holidays and "Alternative holiday" in en:
            reasons.append(f"대체공휴일 휴관({ko})")
        if rule.elections and not rule.public_holidays and "Election" in en:
            reasons.append(f"선거일 휴관({ko})")
        if _hours_closed(lib, "holiday") and not rule.public_holidays:
            reasons.append(f"공휴일 휴관({ko}, 공휴일 운영시간 00:00~00:00)")
    if rule.festival_weekends and _festival_weekend(d) and not _is_festival(d):
        reasons.append("명절 연휴와 이어지는 주말 휴관")
    if wd == 5 and _hours_closed(lib, "sat") and 5 not in rule.weekly:
        reasons.append("토요일 휴관(토요일 운영시간 00:00~00:00)")
    return reasons


def is_regular_closed(lib: Any, d: date) -> bool:
    """`d`가 그 도서관의 정기 휴관일이면 True."""
    return bool(regular_closure_reasons(lib, d))
