"""휴관 통합 판정 (작업 카드 T16, decisions.md D11·D13-10·D14).

`status(lib, date) -> DayStatus`: 그날 그 도서관에서 **대출**이 되는지와 대출 창(자료실 시간), 근거.

- 닫힘 = 정기 규칙(rules.py) **또는** 공지 이벤트(scope all·rooms, confidence >= 0.6). 보수적 합집합.
- 공지의 `special_service`(특별 개관)만 정기 휴관을 뒤집는다.
- `children_room` 이벤트는 어린이도서관(site_path가 c로 시작)이면 rooms로, 아니면 경고만.
- confidence < 0.6 이벤트는 닫지 않고 경고만.
- 대출 창 = `loan_hours`가 있으면 그것, 없으면 운영시간 ∩ 09:00~18:00 + 경고 (07~23시는 열람실 시간).
- `short_hours` 이벤트에 `hours`가 있으면 대출 창을 그만큼 좁힌다.
"""
from __future__ import annotations

import json
import pathlib
from collections import defaultdict
from datetime import date
from typing import Iterable, Protocol

from ..models import ClosureEvent, DayStatus, Library, hhmm_to_min, min_to_hhmm
from .rules import WEEKDAY_NAMES, holiday_name, parse_rule, regular_closure_reasons

MIN_CONFIDENCE = 0.6
DEFAULT_LOAN_WINDOW = ("09:00", "18:00")
WARN_LOAN_HOURS = "자료실 운영시간 미확인, 09~18시로 가정"
WARN_NO_NOTICE_SOURCE = "공지 미수집 도서관, 방문 전 확인"
WARN_REGULAR_ONLY = "임시 휴관 공지는 반영되지 않음 (공공데이터의 정기 휴관·자료실 휴실만 적용)"
WARN_ROOMS_REST_UNKNOWN = "자료실 정기 휴실 요일이 공공데이터에 없음, 방문 전 도서관에 확인"
# 표준데이터 휴관일 문장에서 날짜로 바꾸지 못한 조각 (예: '재단창립기념일'). 정기 휴관 없음으로 보지 않고 경고한다.
WARN_RULE_UNPARSED = "정기 휴관일 안내 중 '{parts}'은(는) 날짜를 알 수 없음, 방문 전 도서관에 확인"


class ClosureResolver(Protocol):
    def status(self, lib: Library, d: date) -> DayStatus: ...


def _slot(lib: Library, d: date) -> str:
    if holiday_name(d):
        return "holiday"
    wd = d.weekday()
    if wd == 5:
        return "sat"
    if wd == 6:
        return "sun"
    return "weekday"


def _hours_value(hours, slot: str) -> str | None:
    if hours is None:
        return None
    value = hours.get(slot)
    if value is None and slot == "sun":  # D11: sun이 null이면 holiday 값을 쓴다
        value = hours.get("holiday")
    return value


def _parse_span(span: str) -> tuple[int, int]:
    start, end = span.split("-")
    return hhmm_to_min(start), min(hhmm_to_min(end) if end != "24:00" else 24 * 60, 24 * 60 - 1)


def _rooms_basis(lib: Library) -> str:
    """휴실 사유 괄호 안: 출처 이름이 있으면 '경기데이터드림 자료실 휴관일', 없으면 '자료실 휴관일 안내'."""
    return f"{lib.hours_source} 자료실 휴관일" if lib.hours_source else "자료실 휴관일 안내"


def loan_window(lib: Library, d: date) -> tuple[tuple[str, str] | None, list[str], list[str]]:
    """(대출 창, 닫힘 이유, 경고). 창이 None이면 그 시간대엔 대출 불가."""
    slot = _slot(lib, d)
    warnings: list[str] = []
    if lib.loan_hours is not None and _hours_value(lib.loan_hours, slot) is not None:
        value = _hours_value(lib.loan_hours, slot)
        if value == "closed":
            return None, [f"자료실 {_slot_label(slot)} 휴실({_rooms_basis(lib)})"], warnings
        s, e = _parse_span(value)
        return (min_to_hhmm(s), min_to_hhmm(e)), [], warnings

    value = _hours_value(lib.hours, slot)
    if value == "closed":
        return None, [f"{_slot_label(slot)} 휴관(운영시간 00:00~00:00)"], warnings
    d_start, d_end = (hhmm_to_min(x) for x in DEFAULT_LOAN_WINDOW)
    if value is None:
        s, e = d_start, d_end
    else:
        hs, he = _parse_span(value)
        s, e = max(hs, d_start), min(he, d_end)
    warnings.append(WARN_LOAN_HOURS)
    if s >= e:
        return None, ["운영시간이 자료실 가정 시간(09~18시)과 겹치지 않음"], warnings
    return (min_to_hhmm(s), min_to_hhmm(e)), [], warnings


def _slot_label(slot: str) -> str:
    return {"weekday": "평일", "sat": "토요일", "sun": "일요일", "holiday": "공휴일"}[slot]


def _event_label(ev: ClosureEvent) -> str:
    scope = {"all": "전체휴관", "rooms": "자료실 휴실", "children_room": "어린이실 휴실"}[ev.scope]
    note = f" — {ev.note}" if ev.note and not ev.note.startswith(scope) else ""
    return f"{scope}(공지){note}"


class Resolver:
    """정기 규칙 + 공지 이벤트. `coverage`는 공지를 확인한 (library_id, 'YYYY-MM') 집합.

    `coverage=None`이면 공지 자료가 아예 없는 상태로 보고 경고를 단다. 같은 내용을 결과 전체에 한 번 붙이는
    호출자(service의 OFFICIAL_NOTE)는 `warn_regular_only=False`로 도서관마다 반복되지 않게 한다.
    """

    def __init__(
        self,
        events: Iterable[ClosureEvent] = (),
        coverage: Iterable[tuple[str, str]] | None = None,
        min_confidence: float = MIN_CONFIDENCE,
        warn_regular_only: bool = True,
    ):
        self._events: dict[tuple[str, date], list[ClosureEvent]] = defaultdict(list)
        for ev in events:
            self._events[(ev.library_id, ev.date)].append(ev)
        for evs in self._events.values():
            evs.sort(key=lambda e: (e.scope, e.type, e.note, e.source_url or ""))
        self._coverage = None if coverage is None else set(coverage)
        self.min_confidence = min_confidence
        self.warn_regular_only = warn_regular_only

    def status(self, lib: Library, d: date) -> DayStatus:
        reasons: list[str] = []
        urls: list[str] = []
        warnings: list[str] = []

        regular = regular_closure_reasons(lib, d)
        events = self._events.get((lib.id, d), [])
        special = [e for e in events if e.type == "special_service" and e.confidence >= self.min_confidence]
        closed = bool(regular) and not special
        if regular and special:
            warnings.append("정기 휴관일이지만 공지에 따라 특별 운영")
            urls += [e.source_url for e in special if e.source_url]
        elif regular:
            reasons += [f"정기 휴관: {r}" for r in regular]

        window_override: tuple[int, int] | None = None
        for ev in events:
            if ev.type == "special_service":
                continue
            if ev.confidence < self.min_confidence:
                warnings.append(f"확실하지 않은 공지: {_event_label(ev)}")
                if ev.source_url:
                    urls.append(ev.source_url)
                continue
            if ev.type == "short_hours" and ev.scope != "children_room":
                if ev.hours:
                    s, e = _parse_span(ev.hours)
                    window_override = (s, e) if window_override is None else (
                        max(s, window_override[0]), min(e, window_override[1]))
                    warnings.append(f"단축 운영(공지): {ev.hours}" + (f" — {ev.note}" if ev.note else ""))
                else:
                    warnings.append(f"단축 운영(공지){' — ' + ev.note if ev.note else ''}")
                if ev.source_url:
                    urls.append(ev.source_url)
                continue
            scope = ev.scope
            if scope == "children_room":
                if lib.is_children:
                    scope = "rooms"
                else:
                    warnings.append(f"어린이실 휴실(공지){' — ' + ev.note if ev.note else ''}")
                    if ev.source_url:
                        urls.append(ev.source_url)
                    continue
            closed = True
            reasons.append(_event_label(ev))
            if ev.source_url:
                urls.append(ev.source_url)

        weekday_char = WEEKDAY_NAMES[d.weekday()]
        if not closed and not special and weekday_char in lib.rooms_closed_weekdays:
            closed = True
            reasons.append(f"매주 {weekday_char}요일 자료실 휴실({_rooms_basis(lib)})")

        unparsed = parse_rule(lib.regular_rule).unknown
        if unparsed:
            warnings.append(WARN_RULE_UNPARSED.format(parts=", ".join(unparsed)))
        if not lib.rooms_rest_known:
            warnings.append(WARN_ROOMS_REST_UNKNOWN)
        if self._coverage is None:
            if self.warn_regular_only:
                warnings.append(WARN_REGULAR_ONLY)
        elif not lib.notice_coverage:
            warnings.append(WARN_NO_NOTICE_SOURCE)
        elif (lib.id, f"{d:%Y-%m}") not in self._coverage:
            warnings.append(f"{d.month}월 휴관안내 미확인, 정기 규칙만 적용")

        window = None
        if not closed:
            window, hour_reasons, hour_warnings = loan_window(lib, d)
            warnings += hour_warnings
            if window is None:
                closed = True
                reasons += hour_reasons
            elif window_override is not None:
                s = max(hhmm_to_min(window[0]), window_override[0])
                e = min(hhmm_to_min(window[1]), window_override[1])
                if s >= e:
                    closed = True
                    reasons.append("단축 운영으로 대출 시간 없음(공지)")
                    window = None
                else:
                    window = (min_to_hhmm(s), min_to_hhmm(e))

        return DayStatus(
            library_id=lib.id,
            date=d,
            borrowable=not closed,
            loan_window=window,
            reasons=_dedupe(reasons),
            source_urls=_dedupe(urls),
            warnings=_dedupe(warnings),
        )


class RegularOnlyResolver(Resolver):
    """공지 없이 정기 규칙 + 대출 창만 (D13-10)."""

    def __init__(self) -> None:
        super().__init__(events=(), coverage=None)


def _dedupe(items: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for x in items:
        seen.setdefault(x, None)
    return list(seen)


def load_closures(paths: Iterable[pathlib.Path]) -> tuple[list[ClosureEvent], set[tuple[str, str]]]:
    """공지 이벤트 파일을 읽는다.

    형식 1: ClosureEvent 목록 (coverage는 이벤트의 (도서관, 달)로 추정)
    형식 2: {"coverage": [{"library_id", "month": "YYYY-MM", ...}], "events": [...]}
    """
    events: list[ClosureEvent] = []
    coverage: set[tuple[str, str]] = set()
    for path in sorted(paths):
        data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
        if isinstance(data, list):
            evs = [ClosureEvent.model_validate(x) for x in data]
            coverage |= {(e.library_id, f"{e.date:%Y-%m}") for e in evs}
        else:
            evs = [ClosureEvent.model_validate(x) for x in data.get("events", [])]
            coverage |= {(c["library_id"], c["month"]) for c in data.get("coverage", [])}
        events += evs
    return events, coverage
