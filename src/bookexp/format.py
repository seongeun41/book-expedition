"""사용자에게 보이는 문구와 포맷터 (HANDOFF T19, decisions.md D10·D12·D13).

- 모든 출력은 입력(PlanSet·Plan·works·libraries·날짜)만으로 정해진다. 현재 시각·난수·UUID를 넣지 않는다.
- 목록 순서: 안은 plan_id순, 못 빌리는 책은 요청한 순서, 뺀 도서관은 가까운 순 (솔버가 정한 순서 그대로).
- 사용자에게 보이는 문구는 전부 한국어.
"""
from __future__ import annotations

import re
from datetime import date as Date
from datetime import timedelta

from bookexp.closures.rules import WEEKDAY_NAMES, holiday_name, regular_closure_reasons
from bookexp.models import Disambiguation, Library, MissingBook, Plan, PlanSet, Visit, Work

WEEKDAYS = "월화수목금토일"
PLAN_TITLES = {"A": "가장 많이 빌리기", "B": "한 곳만 들르기", "C": "가장 가까운 곳"}
MODE_TEXT = {"walk": "도보", "bike": "자전거", "transit": "대중교통", "car": "자동차"}
STAY_MIN = 20  # solver.STAY_MIN과 같다 (도서관마다 머무는 시간)
MEMO_LIMIT = 200


# ── 공용 헬퍼 ───────────────────────────────────────────────────────


def _work_title(works: dict, work_id: str) -> str:
    work = works.get(work_id)
    return work.display.title if work is not None else f"(미확인 작품 {work_id})"


def _lib_name(libraries: dict[str, Library], library_id: str) -> str:
    lib = libraries.get(library_id)
    return lib.name if lib is not None else library_id


def _date_long(d: Date) -> str:
    return f"{d.month}월 {d.day}일 ({WEEKDAYS[d.weekday()]})"


def _date_short(d: Date) -> str:
    return f"{d.month}/{d.day}({WEEKDAYS[d.weekday()]})"


def _md(d: Date) -> str:
    return f"{d.month}/{d.day}"


def _km(r: float) -> str:
    return f"{r:g}"


def _return_date(library_id: str, visit_date: Date, libraries: dict[str, Library]) -> Date | None:
    """반납 예정일 = 방문일 + loan_days. 표준데이터에 loan_days가 없으면 None."""
    lib = libraries.get(library_id)
    if lib is None or lib.loan_days is None:
        return None
    return visit_date + timedelta(days=lib.loan_days)


def closed_on(lib: Library | None, d: Date) -> bool:
    """그날 그 도서관에서 반납(자료실 이용)이 안 될 것 같은지: 정기 휴관, 매주 자료실 휴실, 공휴일 자료실 휴실.
    반납일을 옮기지는 않는다 (연장 규칙은 공공데이터에 없다)."""
    if lib is None:
        return False
    if regular_closure_reasons(lib, d) or WEEKDAY_NAMES[d.weekday()] in lib.rooms_closed_weekdays:
        return True
    return bool(holiday_name(d) and lib.loan_hours is not None and lib.loan_hours.holiday == "closed")


RETURN_CLOSED_NOTE = "휴관일 — 실제 반납일은 도서관에서 확인"


# ── 채팅 응답 본문 ──────────────────────────────────────────────────


# 채팅 본문 원칙 (화면이 마크다운을 그리든 안 그리든 똑같이 읽히게):
# - 제목·굵게(###, **)를 쓰지 않는다. 덩어리는 빈 줄로 나누고, 여러 줄 항목은 목록("1." "-")으로 쓴다.
# - 안마다 첫 줄에 핵심 숫자(권수·이동 시간)를 둔다. 같은 내용을 두 번 쓰지 않는다
#   (계산 근거·도서관별 권수는 구조화 데이터 planset에만 둔다).
# - 휴관 사유는 "무엇 · 언제 · 출처" 한 줄.


def _cause_line(m: MissingBook, works: dict, libraries: dict[str, Library], no_plan: bool = False) -> str:
    title = _work_title(works, m.work_id)
    if no_plan and m.cause == "capacity":  # 안이 없을 때는 '한도' 탓이 아니다 — 위의 이유 때문
        return f"- {title} — 위 이유로 담지 못함"
    names = ", ".join(_lib_name(libraries, lid) for lid in m.library_ids)
    text = {
        "closed_only": f"휴관·휴실 도서관에만 있음 ({names})" if names else "휴관·휴실 도서관에만 있음",
        "on_loan": f"모두 대출 중 ({names})" if names else "모두 대출 중",
        "not_held": "반경 안 도서관에 없음",
        "capacity": "대출 한도·방문 수·시간 때문에 담지 못함",
    }[m.cause]
    return f"- {title} — {text}"


_REGULAR = re.compile(r"^정기 휴관: (.+?) 휴관(?:\((.+)\))?$")
_WEEKLY_ROOMS = re.compile(r"^매주 (.)요일 자료실 휴실(?:\((.+?) 자료실 휴관일\)|\(자료실 휴관일 안내\))?$")
_SLOT_ROOMS = re.compile(r"^자료실 (.+?) 휴실(?:\((.+?) 자료실 휴관일\)|\(자료실 휴관일 안내\))?$")


def reason_display(reason: str) -> str:
    """판정 사유 → "무엇 · 언제 · 출처". 모르는 형식은 그대로 둔다.

    '정기 휴관: 셋째 주 금요일 휴관' → '정기 휴관 · 셋째 주 금요일 · 표준데이터'
    '매주 금요일 자료실 휴실(경기데이터드림 자료실 휴관일)' → '자료실 휴실 · 매주 금요일 · 경기데이터드림'
    """
    parts = []
    for r in reason.split("; "):
        if m := _REGULAR.match(r):
            when = m.group(1) + (f"({m.group(2)})" if m.group(2) else "")
            parts.append(f"정기 휴관 · {when} · 표준데이터")
        elif m := _WEEKLY_ROOMS.match(r):
            parts.append(" · ".join(x for x in ("자료실 휴실", f"매주 {m.group(1)}요일", m.group(2)) if x))
        elif m := _SLOT_ROOMS.match(r):
            parts.append(" · ".join(x for x in ("자료실 휴실", m.group(1), m.group(2)) if x))
        else:
            parts.append(r)
    return " / ".join(parts)


def _return_line(plan: Plan, libraries: dict[str, Library], visit_date: Date) -> str:
    rets = [(v.library_id, v.library_name, _return_date(v.library_id, visit_date, libraries)) for v in plan.visits]
    closed = {lid for lid, _, r in rets if r is not None and closed_on(libraries.get(lid), r)}
    known = {r for _, _, r in rets if r is not None}
    if len(known) == 1 and all(r is not None for _, _, r in rets):
        r = known.pop()
        mark = f" ({RETURN_CLOSED_NOTE})" if closed and len(closed) == len(rets) else (
            f" ({'·'.join(n for lid, n, _ in rets if lid in closed)} {RETURN_CLOSED_NOTE})" if closed else "")
        return f"반납 예정 {r.month}월 {r.day}일{mark}"
    parts = []
    for lid, name, r in rets:
        if r is None:
            parts.append(f"{name} 대출기간 미확인")
        else:
            parts.append(f"{name} {r.month}월 {r.day}일" + (" (휴관일)" if lid in closed else ""))
    tail = f" — 휴관일은 실제 반납일을 도서관에서 확인" if closed else ""
    return "반납 예정 " + ", ".join(parts) + tail


def homepage_url(lib: Library | None) -> str | None:
    """도서관 홈페이지 주소 (표준데이터). scheme이 없으면 http://를 붙인다 (https 사이트는 대개 넘겨 준다)."""
    raw = (lib.homepage or "").strip() if lib is not None else ""
    if not raw:
        return None
    return raw if raw.startswith(("http://", "https://")) else "http://" + raw


def _plan_block(
    plan: Plan,
    ps: PlanSet,
    works: dict,
    libraries: dict[str, Library],
) -> list[str]:
    visit_date = ps.request.date
    total = sum(len(v.books) for v in plan.visits)
    title = PLAN_TITLES.get(plan.plan_id, plan.label)
    out = [f"{plan.plan_id}안 · {title} — {total}권 · 이동 {plan.travel_min}분", ""]
    prev = ps.request.origin.label
    for i, v in enumerate(plan.visits, 1):
        # 구간은 이어진다: 첫 곳은 출발지에서, 다음 곳은 앞 도서관에서
        how = f"{prev}에서 {MODE_TEXT[v.mode]} {v.leg_min}분"
        if v.wait_min > 0:  # 자료실이 열기 전에 도착: 대출 시작 시각과 실제 도착 시각을 함께
            h, mi = (int(x) for x in v.arrive_at.split(":"))
            raw = h * 60 + mi - v.wait_min
            out.append(f"{i}. {v.library_name} · {v.arrive_at}부터 이용 ({raw // 60:02d}:{raw % 60:02d} 도착 · {how})")
        else:
            out.append(f"{i}. {v.library_name} · {v.arrive_at} 도착 ({how})")
        prev = v.library_name
        out.append("   - " + " · ".join(_work_title(works, b.work_id) for b in v.books))
        link = homepage_url(libraries.get(v.library_id))
        if link:  # 대출 가능 여부는 전날 기준이라, 지금 상태는 도서관 홈페이지에서 (수집하지 않고 링크만)
            out.append(f"   - 지금 대출 가능 확인: {link}")
    tail = _return_line(plan, libraries, visit_date)
    everywhere = {m.work_id for m in ps.missing}
    only_here = [w for w in plan.books_missing if w not in everywhere]
    if only_here:  # 다른 안에서는 빌리는 책 (모든 안에서 못 빌리는 책은 아래 한 번만)
        tail += " · 이 안에서 빠지는 책: " + ", ".join(_work_title(works, w) for w in only_here)
    out += ["", tail]
    if plan.warnings:
        out += ["", "확인할 점"] + [f"- {w.replace(': ', ' — ', 1)}" for w in plan.warnings]
    return out + [""]


def _travel_notes(plans: list[Plan]) -> list[str]:
    """이동 시간 각주: 머무는 시간(여러 곳 들르는 안이 있을 때), 시간 출처."""
    visits = [v for p in plans for v in p.visits]
    notes = []
    if any(len(p.visits) > 1 for p in plans):
        notes.append(f"도서관마다 {STAY_MIN}분 머문 뒤 다음 곳으로 출발하는 것으로 계산했습니다.")
    kakao = {v.mode for v in visits if v.leg_source == "kakao"}
    estimated = sorted({v.mode for v in visits if v.leg_source == "estimate"}, key=list(MODE_TEXT).index)
    if "car" in kakao:
        notes.append("자동차 시간은 카카오모빌리티 길찾기(출발 시각 기준 예상 교통) 결과입니다.")
    on_map = sorted(kakao - {"car"}, key=list(MODE_TEXT).index)
    if on_map:
        tail = " (대중교통은 출발 시각과 무관한 기준 시간)" if "transit" in on_map else ""
        notes.append("·".join(MODE_TEXT[m] for m in on_map) + f" 시간은 카카오맵 길찾기 결과입니다{tail}.")
    if estimated:
        names = "·".join(MODE_TEXT[m] for m in estimated)
        notes.append(f"{names} 시간은 직선거리 기반 추정입니다.")
    return [" ".join(notes), ""] if notes else []


def format_planset(ps: PlanSet, works: dict[str, Work], libraries: dict[str, Library]) -> str:
    """PlanSet을 채팅 응답 본문(한국어)으로 바꾼다. 마크다운을 그리지 않는 화면에서도 그대로 읽힌다."""
    req = ps.request
    head = f"{_date_long(req.date)} {req.depart_at} · {req.origin.label} 출발 · 반경 {_km(req.radius_km)}km"
    if req.transport != ["walk", "transit"]:  # 기본(도보+대중교통)이 아니면 고른 수단을 보여 준다
        head += " · " + "·".join(MODE_TEXT[m] for m in req.transport)
    out: list[str] = [head, ""]
    d = ps.data_as_of
    if d is not None and (req.date - d).days > 1:  # 오늘이 아닌 날: 그날 서가 상태는 모른다
        out += [f"※ 미리 짜는 계획입니다. 대출 가능 여부는 {d.month}월 {d.day}일 기준이라, "
                f"{req.date.month}월 {req.date.day}일에 책이 서가에 있을지는 알 수 없습니다. "
                "휴관·자료실 시간은 그날 기준입니다.", ""]

    if ps.disambiguation:
        out += [format_disambiguation(ps.disambiguation), ""]

    plans = sorted(ps.plans, key=lambda p: p.plan_id)
    if plans:
        for plan in plans:
            out += _plan_block(plan, ps, works, libraries)
    else:
        out += ["조건에 맞는 방문 안을 찾지 못했습니다.", ""]
        if ps.no_plan_reasons:
            out += [f"- {r}" for r in ps.no_plan_reasons] + [""]

    if ps.missing:
        out += ["못 빌리는 책", ""]
        out += [_cause_line(m, works, libraries, no_plan=not plans) for m in ps.missing]  # 요청한 순서
        out.append("")

    if ps.excluded:
        # 찾는 책이 있던 곳만 한 줄씩, 나머지는 이름만 한 줄로 접는다 (가까운 순)
        holding = [e for e in ps.excluded if e.works_held or not e.reason or "사용자가" in e.reason]
        others = [e for e in ps.excluded if e not in holding]
        out += ["이날 뺀 도서관", ""]
        for e in holding:
            basis = f" (근거: {e.source_url})" if e.source_url else ""
            out.append(f"- {e.library_name} — {reason_display(e.reason)}{basis}")
        if others:
            names = ", ".join(e.library_name for e in others)
            out.append(f"- 그 밖에 이날 쉬는 곳 {len(others)}곳: {names}" if holding
                       else f"- 이날 쉬는 곳 {len(others)}곳: {names}")
        out.append("")

    if ps.radius_suggestion is not None:
        rs = ps.radius_suggestion
        names = ", ".join(_lib_name(libraries, lid) for lid in rs.library_ids)
        tail = f" ({names})" if names else ""
        out += [f"반경을 {_km(rs.radius_km)}km로 넓히면 {rs.extra_books}권을 더 빌릴 수 있습니다{tail}.", ""]

    out += _travel_notes(plans)
    if ps.data_as_of is not None:
        d = ps.data_as_of
        where = "위 링크(도서관 홈페이지)" if plans else "도서관 홈페이지"
        out += [f"대출 가능 여부는 {d.month}월 {d.day}일 기준(전날)입니다. 방문 전에 {where}에서 "
                "책 제목으로 지금 상태를 확인하세요.", ""]
    else:
        out += ["데이터 기준일 미확인: 대출 가능 여부는 방문 전에 도서관 홈페이지에서 확인하세요.", ""]

    for w in ps.warnings:
        out += [f"※ {w}", ""]
    return "\n".join(out).rstrip() + "\n"


# ── 동명이서 선택지 ─────────────────────────────────────────────────


def _topic(word: str) -> str:
    """주제 조사: 받침 있으면 '은', 없으면 '는', 한글이 아니면 '은(는)'."""
    last = word.rstrip()[-1:] or " "
    if not "가" <= last <= "힣":
        return "은(는)"
    return "은" if (ord(last) - 0xAC00) % 28 else "는"


def format_disambiguation(items: list[Disambiguation]) -> str:
    """동명 책 선택지. 번호는 항목마다 1부터 다시 매긴다."""
    if not items:
        return "동명 책이 없습니다."
    lines: list[str] = []
    for item in items:
        lines += [f"'{item.query}'{_topic(item.query)} 같은 제목의 책이 여러 권입니다. 번호로 골라 주세요.", ""]
        for i, work in enumerate(item.options, 1):
            d = work.display
            meta = " · ".join(x for x in (d.author, d.publisher, d.year) if x)  # 모르는 칸은 비운다
            lines.append(f"{i}. {d.title}" + (f" — {meta}" if meta else ""))
        lines.append("")
    return "\n".join(lines).rstrip()


# ── 나챗방 요약 (200자 이내) ────────────────────────────────────────


def _clip(text: str, limit: int | None) -> str:
    if limit is None or len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def summarize_for_memo(plan: Plan, works: dict[str, Work], libraries: dict[str, Library], date: Date) -> str:
    """카카오톡 나에게 보내기용 요약. 반드시 200자 이내.

    순서: 전체 제목 → 제목 축약(12·8·5자) → 뒤에서부터 접기("외 N권").
    """
    if not plan.visits:
        return "[책 원정대] 빌릴 수 있는 안이 없습니다."

    titles = [_work_title(works, b.work_id) for v in plan.visits for b in v.books]
    total = len(titles)

    def render(name_limit: int | None, title_limit: int | None, keep: int) -> str:
        out = [f"[책 원정대] {_date_short(date)} 방문 {len(plan.visits)}곳 · 총 {total}권"]
        idx = 0
        for i, v in enumerate(plan.visits, 1):
            shown: list[str] = []
            for _ in v.books:
                if idx < keep:
                    shown.append(_clip(titles[idx], title_limit))
                idx += 1
            ret = _return_date(v.library_id, date, libraries)
            ret_txt = (f"반납 {_md(ret)}" + ("(휴관)" if closed_on(libraries.get(v.library_id), ret) else "")
                       if ret else "반납 미확인")
            name = _clip(v.library_name, name_limit)
            out.append(f"{i}. {name} {v.arrive_at} · {len(v.books)}권 · {ret_txt}")
            if shown:
                out.append("   " + ", ".join(shown))
        if keep < total:
            out.append(f"   외 {total - keep}권")
        return "\n".join(out)

    # 1) 제목 전부 → 2) 제목 축약 → 3) 뒤에서부터 접기(도서관 이름도 축약)
    candidates = [render(None, None, total), render(None, 12, total), render(None, 8, total),
                  render(None, 5, total), render(10, 5, total)]
    candidates += [render(10, 5, k) for k in range(total - 1, -1, -1)]
    for text in candidates:
        if len(text) <= MEMO_LIMIT:
            return text
    # 방문 수가 극단적으로 많을 때의 마지막 안전장치
    return render(10, 5, 0)[: MEMO_LIMIT - 1] + "…"


# ── 톡캘린더 등록용 ─────────────────────────────────────────────────


def calendar_events(plan: Plan, libraries: dict[str, Library], date: Date) -> list[dict]:
    """방문 일정과 반납 예정일을 `{title, date, time, note}` 목록으로 만든다.

    - 방문: time = 도착 시각(HH:MM).
    - 반납: time = "" (종일). 대출기간을 알 수 없는 도서관은 반납 일정을 만들지 않는다.
    """
    events: list[dict] = []
    for v in plan.visits:
        events.append(
            {
                "title": f"도서관 방문: {v.library_name}",
                "date": date.isoformat(),
                "time": v.arrive_at,
                "note": f"빌릴 책 {len(v.books)}권 · {MODE_TEXT[v.mode]} {v.leg_min}분",
            }
        )
        ret = _return_date(v.library_id, date, libraries)
        if ret is not None:
            events.append(
                {
                    "title": f"반납 예정: {v.library_name}",
                    "date": ret.isoformat(),
                    "time": "",
                    "note": f"대출일 {date.isoformat()} + 대출기간 {libraries[v.library_id].loan_days}일"
                            + (f" ({RETURN_CLOSED_NOTE})" if closed_on(libraries.get(v.library_id), ret) else ""),
                }
            )
    return events
