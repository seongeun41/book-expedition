"""운영자 확인 휴관 대장 → 검증 → `{coverage, events}` (작업 카드 T14′, decisions.md D19·D20).

사람이 도서관 공지·달력을 보고 적은 YAML을 표준데이터 정기 규칙과 대조해 검증하고,
`resolver.load_closures`의 형식 2로 바꾼다. 네트워크를 쓰지 않고, 출력에 실행 시각을 넣지 않는다.

검증 (하나라도 걸리면 결과를 쓰지 않는다)
- V1 스키마: 알 수 없는 도서관 id·키는 오류
- V2 day가 그 달에 있고 wd가 실제 요일과 같다
- V3 같은 날이 closed_all과 closed_rooms·special_open에 동시에 있지 않다
- V4 정기 규칙(rules.py)이 휴관이라고 한 날은 closed_all·special_open·rule_exceptions 중 하나에 있다
- V5 weekly_rooms_closed 요일의 모든 날이 closed_all ∪ closed_rooms에 있다
- V6 confirmed면 notice_url·posted_at·checked_at 필수(근거가 달력 URL이면 posted_at 생략 가능), URL은 https://www.snlib.go.kr/{path}/로 시작, posted_at <= checked_at
- V7 strict: 필수 4곳이 confirmed + calendar_checked + rechecked_at
"""
from __future__ import annotations

import calendar
import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..models import Library
from .rules import WEEKDAY_NAMES, holiday_name, regular_closure_reasons

REQUIRED = ("sn-cpg", "sn-ct", "sn-pg", "sn-sh")
TARGET = ("sn-bd", "sn-bt", "sn-gd", "sn-jw", "sn-sn", "sn-uj")
STATUSES = ("confirmed", "not_posted", "unchecked")
DAY_LISTS = ("closed_all", "closed_rooms", "short_hours", "special_open", "children_room_closed", "extra",
             "uncertain", "rule_exceptions")
LIB_KEYS = {"status", "notice_title", "notice_url", "posted_at", "checked_at", "rechecked_at", "calendar_checked",
            "weekly_rooms_closed", *DAY_LISTS}
ITEM_KEYS = {
    "closed_all": {"day", "wd", "note"},
    "closed_rooms": {"day", "wd", "note"},
    "short_hours": {"day", "wd", "hours", "note"},
    "special_open": {"day", "wd", "note"},
    "children_room_closed": {"day", "wd", "note"},
    "extra": {"day", "wd", "scope", "note", "url", "posted_at"},
    "uncertain": {"day", "wd", "scope", "note"},
    "rule_exceptions": {"day", "wd", "note"},
}
REQUIRED_ITEM_KEYS = {"short_hours": {"hours"}, "extra": {"scope", "url"}, "uncertain": {"scope"}}
SCOPE_NAME = {"all": "전체휴관", "rooms": "자료실 휴실", "children_room": "어린이실 휴실"}
SNLIB = "https://www.snlib.go.kr/"


class LedgerError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("\n".join(errors))


@dataclass
class LedgerResult:
    month: str
    coverage: list[dict[str, Any]]
    events: list[dict[str, Any]]
    review_md: str
    warnings: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        payload = {"month": self.month, "coverage": self.coverage, "events": self.events}
        return json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def _to_date(v: Any) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v))


def _month_days(month: str) -> tuple[int, int, int]:
    y, m = (int(x) for x in month.split("-"))
    return y, m, calendar.monthrange(y, m)[1]


def build(ledger: dict[str, Any], libraries: list[Library], *, strict: bool = False) -> LedgerResult:
    """대장 dict를 검증하고 변환한다. 실패하면 모든 오류를 모아 `LedgerError`."""
    errors: list[str] = []
    warnings: list[str] = []
    libs = {lb.id: lb for lb in libraries}

    month = str(ledger.get("month", ""))
    try:
        year, mon, ndays = _month_days(month)
    except (ValueError, TypeError):
        raise LedgerError([f"month는 'YYYY-MM' 형식이어야 합니다: {month!r}"]) from None
    for k in set(ledger) - {"month", "libraries"}:
        errors.append(f"알 수 없는 최상위 키: {k}")
    entries = ledger.get("libraries") or {}
    if not isinstance(entries, dict):
        raise LedgerError(["libraries는 도서관 id를 키로 하는 표여야 합니다"])

    coverage: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    review_rows: list[tuple[str, str, str, list[int], list[str]]] = []

    for lib_id in REQUIRED:
        if lib_id not in entries:
            (errors if strict else warnings).append(f"[{lib_id}] 필수 도서관이 대장에 없습니다")

    for lib_id in sorted(entries):
        e = entries[lib_id] or {}
        where = f"[{lib_id}]"
        lib = libs.get(lib_id)
        if lib is None:
            errors.append(f"{where} 대상 도서관이 아닙니다 (snlib 공공도서관 id만 가능)")
            continue
        for k in sorted(set(e) - LIB_KEYS):
            errors.append(f"{where} 알 수 없는 키: {k}")
        status = e.get("status", "unchecked")
        if status not in STATUSES:
            errors.append(f"{where} status는 {'/'.join(STATUSES)} 중 하나: {status!r}")
            continue

        # V2: 날짜·요일 쌍
        parsed: dict[str, list[tuple[date, dict]]] = {}
        for lst in DAY_LISTS:
            items = e.get(lst) or []
            if not isinstance(items, list):
                errors.append(f"{where} {lst}는 목록이어야 합니다")
                continue
            parsed[lst] = []
            for i, item in enumerate(items):
                tag = f"{where} {lst}[{i}]"
                if not isinstance(item, dict):
                    errors.append(f"{tag} {{day, wd, ...}} 형식이어야 합니다")
                    continue
                for k in sorted(set(item) - ITEM_KEYS[lst]):
                    errors.append(f"{tag} 알 수 없는 키: {k}")
                for k in sorted(REQUIRED_ITEM_KEYS.get(lst, set()) - set(item)):
                    errors.append(f"{tag} {k}가 필요합니다")
                day, wd = item.get("day"), item.get("wd")
                if not isinstance(day, int) or not 1 <= day <= ndays:
                    errors.append(f"{tag} day {day!r}는 {month}에 없는 날입니다")
                    continue
                d = date(year, mon, day)
                actual = WEEKDAY_NAMES[d.weekday()]
                if wd != actual:
                    errors.append(f"{tag} {mon}/{day}는 {actual}요일인데 wd={wd!r}로 적혀 있습니다")
                    continue
                if lst in ("extra", "uncertain") and item.get("scope") not in SCOPE_NAME:
                    errors.append(f"{tag} scope는 all/rooms/children_room 중 하나")
                    continue
                parsed[lst].append((d, item))

        if status != "confirmed":
            if any(parsed.get(lst) for lst in DAY_LISTS):
                errors.append(f"{where} status가 {status}인데 날짜가 적혀 있습니다 (confirmed로 바꾸거나 비우세요)")
            if lib_id in REQUIRED:
                (errors if strict else warnings).append(f"{where} 필수 도서관인데 status={status}")
            elif lib_id in TARGET:
                warnings.append(f"{where} 목표 도서관 미입력 (status={status})")
            continue

        # V6: 근거
        url = e.get("notice_url") or ""
        try:
            posted, checked, rechecked = (_to_date(e.get(k)) for k in ("posted_at", "checked_at", "rechecked_at"))
        except ValueError as ex:
            errors.append(f"{where} 날짜 형식 오류(YYYY-MM-DD): {ex}")
            continue
        calendar_only = "/calendar.do" in url  # 근거가 도서관 달력이면 게시일이 없다 (D22)
        if not url or checked is None or (posted is None and not calendar_only):
            errors.append(f"{where} confirmed면 notice_url·posted_at·checked_at이 모두 필요합니다 "
                          "(근거가 도서관 달력이면 posted_at은 생략 가능)")
        elif not url.startswith(f"{SNLIB}{lib.site_path}/"):
            errors.append(f"{where} notice_url은 {SNLIB}{lib.site_path}/ 로 시작해야 합니다: {url}")
        if posted and checked and posted > checked:
            errors.append(f"{where} posted_at({posted})이 checked_at({checked})보다 늦습니다")
        if rechecked and checked and rechecked < checked:
            errors.append(f"{where} rechecked_at({rechecked})이 checked_at({checked})보다 이릅니다")
        if strict and lib_id in REQUIRED and (not e.get("calendar_checked") or rechecked is None):
            errors.append(f"{where} 제출용(--strict): calendar_checked: true와 rechecked_at이 필요합니다")

        days = {lst: {d for d, _ in parsed.get(lst, [])} for lst in DAY_LISTS}
        # V3
        for lst in ("closed_rooms", "special_open"):
            both = sorted(days["closed_all"] & days[lst])
            if both:
                errors.append(f"{where} 같은 날이 closed_all과 {lst}에 모두 있습니다: "
                              + ", ".join(f"{d.day}일" for d in both))
        # V4: 정기 규칙 대조
        allowed = days["closed_all"] | days["special_open"] | days["rule_exceptions"]
        regular_days = [date(year, mon, x) for x in range(1, ndays + 1)
                        if regular_closure_reasons(lib, date(year, mon, x))]
        for d in regular_days:
            if d not in allowed:
                why = ", ".join(regular_closure_reasons(lib, d))
                errors.append(f"{where} {d.month}/{d.day}({WEEKDAY_NAMES[d.weekday()]})은 표준데이터 규칙상 휴관({why})인데 "
                              "대장에 없습니다 — 공지를 다시 보거나 rule_exceptions에 사유를 적으세요")
        # V5: 매주 X요일 자료실 휴실
        weekly = e.get("weekly_rooms_closed") or []
        closed_any = days["closed_all"] | days["closed_rooms"]
        for w in weekly:
            if w not in WEEKDAY_NAMES:
                errors.append(f"{where} weekly_rooms_closed의 요일은 월~일 한 글자: {w!r}")
                continue
            missing = [x for x in range(1, ndays + 1)
                       if WEEKDAY_NAMES[date(year, mon, x).weekday()] == w and date(year, mon, x) not in closed_any]
            if missing:
                errors.append(f"{where} '매주 {w}요일 자료실 휴실'인데 빠진 날: " + ", ".join(f"{x}일" for x in missing))

        cov = {"library_id": lib_id, "month": month, "notice_url": url,
               "posted_at": posted.isoformat() if posted else None,
               "checked_at": checked.isoformat() if checked else None,
               "rechecked_at": rechecked.isoformat() if rechecked else None}
        coverage.append(cov)

        def add(d: date, scope: str, type_: str | None, note: str | None, *, hours=None, src=None, posted_at=None,
                confidence=1.0):
            if type_ is None:
                type_ = "holiday" if holiday_name(d) else ("regular" if regular_closure_reasons(lib, d) else "temporary")
            events.append({
                "library_id": lib_id, "date": d.isoformat(), "scope": scope, "type": type_,
                "hours": hours, "note": note or SCOPE_NAME[scope], "source_url": src or url,
                "posted_at": (posted_at or (posted.isoformat() if posted else None)), "confidence": confidence,
            })

        for d, it in parsed["closed_all"]:
            add(d, "all", None, it.get("note"))
        for d, it in parsed["closed_rooms"]:
            add(d, "rooms", None, it.get("note"))
        for d, it in parsed["children_room_closed"]:
            add(d, "children_room", None, it.get("note"))
        for d, it in parsed["short_hours"]:
            add(d, "all", "short_hours", it.get("note") or "단축 운영", hours=it["hours"])
        for d, it in parsed["special_open"]:
            add(d, "all", "special_service", it.get("note") or "특별 개관")
        for d, it in parsed["extra"]:
            add(d, it["scope"], None, it.get("note"), src=it["url"], posted_at=it.get("posted_at"))
        for d, it in parsed["uncertain"]:
            add(d, it["scope"], None, it.get("note"), confidence=0.5)

        # 되읽기 한 줄 달력과 '규칙상 열림인데 대장상 닫힘' 날짜
        marks = []
        for x in range(1, ndays + 1):
            d = date(year, mon, x)
            if d in days["closed_all"]:
                marks.append("전")
            elif d in days["closed_rooms"]:
                marks.append("자")
            elif d in days["short_hours"]:
                marks.append("단")
            elif d in days["children_room_closed"]:
                marks.append("어")
            elif d in days["special_open"]:
                marks.append("특")
            else:
                marks.append("·")
        extra_closed = sorted(x for x in range(1, ndays + 1) if date(year, mon, x) in closed_any
                              and date(year, mon, x) not in regular_days)
        notes = [f"{d.day}일 {it.get('note', '')}".strip() for d, it in parsed["rule_exceptions"]]
        review_rows.append((lib_id, lib.std_name, "".join(marks), extra_closed, notes))

    if errors:
        raise LedgerError(errors)

    events.sort(key=lambda ev: (ev["library_id"], ev["date"], ev["scope"], ev["type"], ev["note"]))
    target_ids = sorted(lb.id for lb in libraries)
    review = _review_md(month, year, mon, ndays, review_rows, len(target_ids), warnings)
    return LedgerResult(month=month, coverage=coverage, events=events, review_md=review, warnings=warnings)


def _review_md(month, year, mon, ndays, rows, n_total, warnings) -> str:
    head = "".join(str(x % 10) for x in range(1, ndays + 1))
    wd = "".join(WEEKDAY_NAMES[date(year, mon, x).weekday()] for x in range(1, ndays + 1))
    total_extra = sum(len(r[3]) for r in rows)
    lines = [
        f"# 휴관 대장 되읽기 — {month}",
        "",
        "도서관 공지·달력에서 만든 휴관 대장을 표준데이터 정기 규칙과 대조·검증해 만든 표다. "
        "확인할 때는 이 표를 도서관 홈페이지 달력과 맞춰 본다.",
        "",
        f"- 반영 도서관: {len(rows)}곳 / 대상 {n_total}곳",
        f"- 표준데이터 규칙으로는 열림인데 대장으로는 대출 불가(전체휴관·자료실 휴실)인 날: 합계 {total_extra}일",
        "",
        "범례: 전=전체휴관, 자=자료실 휴실, 단=단축 운영, 어=어린이실 휴실, 특=특별 개관, ·=공지상 변동 없음",
        "",
        "```text",
        f"{'':<8}{head}",
        f"{'':<8}{wd}",
    ]
    for lib_id, name, marks, _, _ in rows:
        lines.append(f"{lib_id:<8}{marks}  {name}")
    lines += ["```", "", "| 도서관 | 규칙상 열림인데 닫힌 날 | 일수 | rule_exceptions |", "|---|---|---|---|"]
    for lib_id, name, _, extra, notes in rows:
        days = ", ".join(f"{x}일" for x in extra) or "-"
        lines.append(f"| {name} ({lib_id}) | {days} | {len(extra)} | {'; '.join(notes) or '-'} |")
    if warnings:
        lines += ["", "## 경고", ""] + [f"- {w}" for w in warnings]
    return "\n".join(lines) + "\n"
