"""사용자에게 보이는 문구와 포맷터 (HANDOFF T19, decisions.md D10·D12·D13).

- 모든 출력은 입력(PlanSet·Plan·works·libraries·날짜)만으로 정해진다. 현재 시각·난수·UUID를 넣지 않는다.
- 목록은 고정 키로 정렬해 출력한다 (안은 plan_id순, 못 빌리는 책은 work_id순, 제외 도서관은 library_id순).
- 사용자에게 보이는 문구는 전부 한국어.
"""
from __future__ import annotations

from datetime import date as Date
from datetime import timedelta

from bookexp.models import Disambiguation, Library, MissingBook, Plan, PlanSet, Visit, Work

WEEKDAYS = "월화수목금토일"
PLAN_TITLES = {"A": "가장 많이 빌리기", "B": "한 곳만 들르기", "C": "가장 가까운 곳"}
CAUSE_TEXT = {
    "not_held": "범위 안 도서관에 소장 없음",
    "on_loan": "소장하지만 모두 대출 중",
    "closed_only": "소장 도서관이 그날 휴관·자료실 휴실",
    "capacity": "대출 한도·방문 수 제한",
}
MODE_TEXT = {"walk": "도보", "transit": "대중교통"}
MEMO_LIMIT = 200


# ── 공용 헬퍼 ───────────────────────────────────────────────────────


def _work_title(works: dict, work_id: str) -> str:
    work = works.get(work_id)
    return work.display.title if work is not None else f"(미확인 작품 {work_id})"


def _lib_name(libraries: dict[str, Library], library_id: str) -> str:
    lib = libraries.get(library_id)
    return lib.std_name if lib is not None else library_id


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


def _cause_text(missing: list[MissingBook], work_id: str) -> str:
    for m in sorted(missing, key=lambda x: (x.work_id, x.cause)):
        if m.work_id == work_id:
            text = CAUSE_TEXT[m.cause]
            return f"{text} ({m.detail})" if m.detail else text
    # missing은 A안 기준이다. A안에서는 빌리지만 이 안에서는 못 빌리는 책
    return "이 안에서 들르는 도서관에서는 빌릴 수 없음 (다른 안 참고)"


# ── 채팅 응답 본문 ──────────────────────────────────────────────────


def _visit_lines(
    visit_no: int,
    visit: Visit,
    works: dict,
    libraries: dict[str, Library],
    visit_date: Date,
) -> list[str]:
    out = [f"{visit_no}. {visit.library_name} — {visit.arrive_at} 도착 ({MODE_TEXT[visit.mode]} {visit.leg_min}분)"]
    for b in visit.books:
        out.append(f"   - 빌릴 책: {_work_title(works, b.work_id)}")
    ret = _return_date(visit.library_id, visit_date, libraries)
    out.append(f"   - 반납 예정: {ret.month}월 {ret.day}일" if ret else "   - 반납 예정: 대출기간 미확인")
    return out


def _plan_block(
    plan: Plan,
    ps: PlanSet,
    works: dict,
    libraries: dict[str, Library],
) -> list[str]:
    visit_date = ps.request.date
    total = sum(len(v.books) for v in plan.visits)
    title = PLAN_TITLES.get(plan.plan_id, plan.label)
    out = [f"### {plan.plan_id}안 · {title}", "", f"총 {total}권 · 이동 편도 {plan.travel_min}분", "", "**방문 순서**"]
    for i, v in enumerate(plan.visits, 1):
        out += _visit_lines(i, v, works, libraries, visit_date)
    if plan.books_missing:
        out += ["", "**못 빌리는 책**"]
        for wid in plan.books_missing:
            out.append(f"- {_work_title(works, wid)}: {_cause_text(ps.missing, wid)}")
    if plan.reasons:
        out += ["", "**근거**"] + [f"- {r}" for r in plan.reasons]
    if plan.warnings:
        out += ["", "**경고**"] + [f"- {w}" for w in plan.warnings]
    return out + [""]


def format_planset(ps: PlanSet, works: dict[str, Work], libraries: dict[str, Library]) -> str:
    """PlanSet을 채팅 응답 본문(한국어, 가벼운 마크다운)으로 바꾼다."""
    req = ps.request
    out: list[str] = [
        f"**{_date_long(req.date)} {req.depart_at} 출발** · 출발지 {req.origin.label} · 반경 {_km(req.radius_km)} km",
        "",
    ]

    if ps.disambiguation:
        out += [format_disambiguation(ps.disambiguation), ""]

    plans = sorted(ps.plans, key=lambda p: p.plan_id)
    if plans:
        for plan in plans:
            out += _plan_block(plan, ps, works, libraries)
    else:
        out += ["### 조건에 맞는 방문 안을 찾지 못했습니다", ""]
        if ps.missing:
            out += ["**못 빌리는 책**"]
            for m in sorted(ps.missing, key=lambda x: (x.work_id, x.cause)):
                text = _cause_text(ps.missing, m.work_id)
                out.append(f"- {_work_title(works, m.work_id)}: {text}")
            out.append("")

    if ps.excluded:
        out += ["### 휴관·휴실로 뺀 도서관"]
        for e in sorted(ps.excluded, key=lambda x: x.library_id):
            basis = f" (근거: {e.source_url})" if e.source_url else ""  # 공공데이터 사유는 문장에 출처가 들어 있다
            out.append(f"- {e.library_name}: {e.reason}{basis}")
            if e.works_held:
                held = ", ".join(_work_title(works, w) for w in e.works_held)
                out.append(f"  - 이 도서관에 있던 해당 책: {held}")
        out.append("")

    if ps.radius_suggestion is not None:
        rs = ps.radius_suggestion
        names = ", ".join(_lib_name(libraries, lid) for lid in rs.library_ids)
        tail = f" ({names})" if names else ""
        out += [
            "### 반경 넓히기 제안",
            f"반경을 {_km(rs.radius_km)} km로 넓히면 {rs.extra_books}권을 더 빌릴 수 있습니다{tail}.",
            "",
        ]

    if ps.data_as_of is not None:
        d = ps.data_as_of
        out.append(f"대출 가능 여부는 {d.month}월 {d.day}일 기준(전날)입니다.")
    else:
        out.append("데이터 기준일 미확인: 대출 가능 여부는 방문 전에 도서관 홈페이지에서 확인하세요.")

    for w in ps.warnings:
        out.append(f"※ {w}")
    return "\n".join(out).rstrip() + "\n"


# ── 동명이서 선택지 ─────────────────────────────────────────────────


def format_disambiguation(items: list[Disambiguation]) -> str:
    """동명 책 선택지. 번호는 항목마다 1부터 다시 매긴다."""
    if not items:
        return "동명 책이 없습니다."
    lines: list[str] = []
    for item in items:
        lines.append(f"'{item.query}' 검색 결과가 여러 권입니다. 번호로 골라 주세요.")
        for i, work in enumerate(item.options, 1):
            d = work.display
            lines.append(
                f"{i}. {d.title} | 저자 {d.author or '미상'} | 출판사 {d.publisher or '미상'} | {d.year or '연도 미상'}"
            )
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
            ret_txt = f"반납 {_md(ret)}" if ret else "반납 미확인"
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
                    "note": f"대출일 {date.isoformat()} + 대출기간 {libraries[v.library_id].loan_days}일",
                }
            )
    return events
