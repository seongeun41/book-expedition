"""방문 계획 솔버 (작업 카드 T09, decisions.md D13).

판단은 여기서만 한다. 같은 입력이면 항상 같은 PlanSet이 나온다:
도서관은 (거리, id) 순, 조합·순열은 정해진 순서로 돌고, 동률은 id 사전순으로 끊는다.
현재 시각·난수를 보지 않는다 (`depart_at`은 normalize_request에서 확정됨).
"""
from __future__ import annotations

import math
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, time
from itertools import combinations, permutations
from typing import Callable, Iterable, Protocol, Sequence

from .closures.resolver import ClosureResolver
from .models import (
    KST,
    Availability,
    BookRequest,
    DayStatus,
    Disambiguation,
    Excluded,
    Library,
    MissingBook,
    Plan,
    PlanSet,
    RadiusSuggestion,
    Visit,
    VisitBook,
    Work,
    hhmm_to_min,
    min_to_hhmm,
    plan_signature,
)
from .router import Leg, Router, haversine_km

MAX_CANDIDATES = 12
STAY_MIN = 20
CLOSE_MARGIN_MIN = 20
EXPANSION_RADII = (5.0, 7.0, 10.0)
EXPANSION_CALL_LIMIT = 300  # 넘으면 반경 확장 재계산 생략 (하루 500건 중 본 요청 몫을 남긴다, D32)


def expansion_call_limit() -> int:
    """반경 확장을 건너뛰는 호출 수. 하루 한도(D4L_DAILY_LIMIT, 기본 500)의 60% — 한도가 늘면 같이 는다 (D35)."""
    from .d4l import daily_soft_limit

    return daily_soft_limit()
DEFAULT_LOAN_LIMIT = 1  # 표준데이터에 대출 권수가 없을 때 (경기 공공 305행은 모두 값이 있음)
LABELS = {"A": "가장 많이 빌리기", "B": "한 곳만 들르기", "C": "가장 가까운 곳"}
DAY_END = 24 * 60

AvailabilityFn = Callable[[float], list[Availability]]


# ── 후보 안 ─────────────────────────────────────────────────────────


@dataclass
class Candidate:
    order: tuple[Library, ...]
    legs: list[Leg]
    arrivals: list[int]  # 대출을 시작할 수 있는 시각(분). 문 열기 전에 도착하면 개관 시각
    assignment: dict[str, tuple[str, str]]  # work_id -> (library_id, isbn)
    travel_min: int
    statuses: dict[str, DayStatus]

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(lb.id for lb in self.order)

    @property
    def books(self) -> int:
        return len(self.assignment)

    def count_at(self, library_id: str) -> int:
        return sum(1 for lid, _ in self.assignment.values() if lid == library_id)

    def rank_key(self) -> tuple:
        return (-self.books, len(self.order), self.travel_min, self.ids)


@dataclass
class SolveContext:
    request: BookRequest
    capacity: Callable[[Library], int]


class Constraint(Protocol):
    name: str

    def check(self, cand: Candidate, ctx: SolveContext) -> tuple[bool, str]: ...


class LoanLimit:
    name = "loan_limit"

    def check(self, cand, ctx):
        for lb in cand.order:
            if cand.count_at(lb.id) > ctx.capacity(lb):
                return False, f"{lb.name} 대출 한도 초과"
        return True, ""


class LoanWindow:
    name = "loan_window"

    def check(self, cand, ctx):
        for lb, t in zip(cand.order, cand.arrivals):
            window = cand.statuses[lb.id].loan_window
            if window is None or t > hhmm_to_min(window[1]) - CLOSE_MARGIN_MIN or t >= DAY_END:
                return False, f"{lb.name} 자료실 마감 전 도착 불가"
        return True, ""


class MaxTravel:
    name = "max_travel_min"

    def check(self, cand, ctx):
        ok = cand.travel_min <= ctx.request.max_travel_min
        return ok, "" if ok else f"이동이 {cand.travel_min}분으로 한도 {ctx.request.max_travel_min}분보다 깁니다"


class FinishBy:
    name = "finish_by"

    def check(self, cand, ctx):
        if not ctx.request.finish_by:
            return True, ""
        limit = hhmm_to_min(ctx.request.finish_by)
        ok = all(t <= limit for t in cand.arrivals)
        return ok, "" if ok else f"{ctx.request.finish_by}까지 도착 불가"


class MustVisit:
    name = "must_visit"

    def check(self, cand, ctx):
        for c in ctx.request.constraints:
            if c.type == "must_visit" and c.library_id not in cand.ids:
                return False, f"{c.library_id} 필수 방문 누락"
        return True, ""


class Exclude:
    name = "exclude"

    def check(self, cand, ctx):
        for c in ctx.request.constraints:
            if c.type == "exclude" and c.library_id in cand.ids:
                return False, f"{c.library_id} 제외 요청"
        return True, ""


class VisitOrder:
    """`visit_order`의 도서관을 모두 들르고, 그 순서대로 (사이에 다른 도서관은 들러도 된다)."""

    name = "visit_order"

    def check(self, cand, ctx):
        want = ctx.request.visit_order
        if not want:
            return True, ""
        ids = list(cand.ids)
        if any(lid not in ids for lid in want):
            return False, "정한 순서의 도서관 누락"
        pos = [ids.index(lid) for lid in want]
        ok = pos == sorted(pos)
        return ok, "" if ok else "정한 방문 순서와 다름"


class ConstraintRegistry:
    """제약 플러그인 레지스트리. 이름순이 아니라 등록 순서대로 검사한다."""

    def __init__(self, constraints: Iterable[Constraint] = ()):
        self._items: dict[str, Constraint] = {}
        for c in constraints:
            self.register(c)

    def register(self, constraint: Constraint) -> None:
        self._items[constraint.name] = constraint

    def unregister(self, name: str) -> None:
        self._items.pop(name, None)

    @property
    def names(self) -> list[str]:
        return list(self._items)

    def check(self, cand: Candidate, ctx: SolveContext) -> tuple[bool, str]:
        name, why = self.first_failure(cand, ctx)
        return name is None, why

    def first_failure(self, cand: Candidate, ctx: SolveContext) -> tuple[str | None, str]:
        """(처음 걸린 제약 이름, 이유). 다 통과하면 (None, "")."""
        for c in self._items.values():
            ok, why = c.check(cand, ctx)
            if not ok:
                return c.name, why
        return None, ""


def default_registry() -> ConstraintRegistry:
    return ConstraintRegistry([LoanLimit(), LoanWindow(), MaxTravel(), FinishBy(), MustVisit(), Exclude(),
                               VisitOrder()])


# ── 배정 (작품 → 도서관) ────────────────────────────────────────────


def _max_flow(options: Sequence[Sequence[int]], caps: Sequence[int]) -> int:
    """작품별 가능한 도서관 목록과 도서관 용량으로 최대 배정 수 (용량 있는 이분 매칭)."""
    slots: list[list[int]] = [[] for _ in caps]

    def augment(w: int, seen: set[int]) -> bool:
        for j in options[w]:
            if j in seen:
                continue
            seen.add(j)
            if len(slots[j]) < caps[j]:
                slots[j].append(w)
                return True
            for k, other in enumerate(slots[j]):
                if augment(other, seen):
                    slots[j][k] = w
                    return True
        return False

    return sum(1 for w in range(len(options)) if augment(w, set()))


def assign_lexicographic(options: list[list[int]], caps: list[int]) -> list[int | None]:
    """최대 배정 중 '요청 순서상 앞 작품을 방문 순서상 앞 도서관에' 둔 것 (D13-4)."""
    target = _max_flow(options, caps)
    caps_left = list(caps)
    result: list[int | None] = []
    assigned = 0
    for i, opts in enumerate(options):
        chosen = None
        for j in sorted(opts):
            if caps_left[j] == 0:
                continue
            caps_left[j] -= 1
            if assigned + 1 + _max_flow(options[i + 1:], caps_left) == target:
                chosen = j
                assigned += 1
                break
            caps_left[j] += 1
        result.append(chosen)
    return result


# ── 솔버 본체 ───────────────────────────────────────────────────────


@dataclass
class _Core:
    ranked: list[Candidate]
    open_libs: list[Library]
    closed: list[tuple[Library, DayStatus]]
    user_excluded: list[Library]
    statuses: dict[str, DayStatus]
    dist: dict[str, float]
    in_radius: list[Library] = field(default_factory=list)  # 반경 안 전부 (제외 요청 뺀 뒤, 12곳 자르기 전)
    considered: list[Library] = field(default_factory=list)  # 실제로 살핀 곳 (가까운 12곳)
    useful: list[Library] = field(default_factory=list)  # 열려 있고 빌릴 책이 있는 곳
    rejects: Counter = field(default_factory=Counter)  # 제약 이름 → 떨어진 후보 수
    first_legs: dict[str, Leg] = field(default_factory=dict)  # 출발지 → 도서관 구간


@dataclass
class Solver:
    router: Router
    resolver: ClosureResolver
    registry: ConstraintRegistry = field(default_factory=default_registry)
    # 조합·순서 탐색에 쓰는 계산기. 주면 탐색은 이것(직선거리 추정)으로 하고, 고른 안만 `router`(카카오 실제 경로)로
    # 다시 잰다 — 탐색 구간은 수십 개라 모두 길찾기로 재면 느리고 호출이 많다. None이면 탐색도 `router`.
    search_router: Router | None = None

    # 작품 w를 도서관 l에서 빌릴 수 있는 ISBN (Work.isbns 순서상 앞의 것)
    @staticmethod
    def _borrowable_isbn(work: Work, lib_id: str, avail: dict[tuple[str, str], Availability]) -> str | None:
        for isbn in work.isbns:
            a = avail.get((lib_id, isbn))
            if a and a.has_book and a.loan_available:
                return isbn
        return None

    @staticmethod
    def _held(work: Work, lib_id: str, avail) -> bool:
        return any((a := avail.get((lib_id, isbn))) and a.has_book for isbn in work.isbns)

    def _capacity(self, request: BookRequest) -> Callable[[Library], int]:
        return lambda lb: (lb.loan_limit if lb.loan_limit is not None else DEFAULT_LOAN_LIMIT) * request.cards

    def _core(self, request: BookRequest, works: list[Work], libraries: list[Library],
              availability: list[Availability]) -> _Core:
        origin = (request.origin.lat, request.origin.lng)
        excluded_ids = {c.library_id for c in request.constraints if c.type == "exclude"}
        dist = {lb.id: haversine_km(origin, (lb.lat, lb.lng)) for lb in libraries}
        in_range = sorted(
            (lb for lb in libraries if lb.in_scope and dist[lb.id] <= request.radius_km + 1e-9),
            key=lambda lb: (dist[lb.id], lb.id),
        )
        user_excluded = [lb for lb in in_range if lb.id in excluded_ids]
        in_radius = [lb for lb in in_range if lb.id not in excluded_ids]
        in_range = in_radius[:MAX_CANDIDATES]
        avail = {(a.library_id, a.isbn): a for a in availability}

        statuses = {lb.id: self.resolver.status(lb, request.date) for lb in in_range}
        open_libs = [lb for lb in in_range if statuses[lb.id].borrowable]
        closed = [(lb, statuses[lb.id]) for lb in in_range if not statuses[lb.id].borrowable]

        # 빌릴 수 있는 책이 하나도 없는 도서관은 조합에 넣어도 버려지므로 미리 뺀다
        useful = [lb for lb in open_libs if any(self._borrowable_isbn(w, lb.id, avail) for w in works)]
        ctx = SolveContext(request=request, capacity=self._capacity(request))
        leg_cache: dict[tuple, Leg] = {}
        # 구간 시간은 요청의 출발 시각 하나로 잰다 (순서마다 시각을 바꾸면 길찾기 호출이 순열 수만큼 늘어난다)
        depart_dt = datetime.combine(request.date, time.fromisoformat(request.depart_at), tzinfo=KST)

        router = self.search_router or self.router

        def leg(a: tuple[float, float], b: Library) -> Leg:
            key = (a, b.id)
            if key not in leg_cache:
                leg_cache[key] = router.leg(a, (b.lat, b.lng), request.transport, depart_dt)
            return leg_cache[key]

        best_by_set: dict[frozenset, Candidate] = {}
        rejects: Counter = Counter()
        depart = hhmm_to_min(request.depart_at)
        for size in range(1, request.max_libraries + 1):
            for combo in combinations(useful, size):
                for order in permutations(combo):
                    pos, t, legs, arrivals, travel = origin, depart, [], [], 0
                    for lb in order:
                        lg = leg(pos, lb)
                        window = statuses[lb.id].loan_window
                        arrive = t + lg.minutes
                        if window is not None:
                            arrive = max(arrive, hhmm_to_min(window[0]))
                        legs.append(lg)
                        arrivals.append(arrive)
                        travel += lg.minutes
                        t = arrive + STAY_MIN
                        pos = (lb.lat, lb.lng)
                    options = [
                        [j for j, lb in enumerate(order) if self._borrowable_isbn(w, lb.id, avail)] for w in works
                    ]
                    caps = [ctx.capacity(lb) for lb in order]
                    picks = assign_lexicographic(options, caps)
                    assignment = {
                        w.work_id: (order[j].id, self._borrowable_isbn(w, order[j].id, avail))
                        for w, j in zip(works, picks)
                        if j is not None
                    }
                    cand = Candidate(order=order, legs=legs, arrivals=arrivals, assignment=assignment,
                                     travel_min=travel, statuses=statuses)
                    if any(cand.count_at(lb.id) == 0 for lb in order):
                        rejects["idle_visit"] += 1  # 들러도 빌릴 책이 없는 곳이 생기는 조합
                        continue
                    failed, _ = self.registry.first_failure(cand, ctx)
                    if failed is not None:
                        rejects[failed] += 1
                        continue
                    key = frozenset(cand.ids)
                    prev = best_by_set.get(key)
                    if prev is None or (-cand.books, cand.travel_min, cand.ids) < (-prev.books, prev.travel_min, prev.ids):
                        best_by_set[key] = cand

        ranked = sorted(best_by_set.values(), key=Candidate.rank_key)
        return _Core(ranked=ranked, open_libs=open_libs, closed=closed, user_excluded=user_excluded,
                     statuses=statuses, dist=dist, in_radius=in_radius, considered=in_range, useful=useful,
                     rejects=rejects, first_legs={lb.id: leg(origin, lb) for lb in useful})

    # ── 결과 만들기 ──

    def _refine(self, picks: list[tuple[str, Candidate]], request: BookRequest
                ) -> list[tuple[str, Candidate, str | None]]:
        """고른 안의 구간만 `router`(실제 경로)로 다시 재서 도착 시각·이동 합계를 고친다. 구간은 함께(병렬) 잰다.

        다시 잰 안이 제약(자료실 마감·이동 한도·도착 시한)에 걸리면 안은 그대로 두고 이유를 경고로 남긴다.
        """
        if self.search_router is None or not picks:
            return [(pid, cand, None) for pid, cand in picks]
        origin = (request.origin.lat, request.origin.lng)
        depart_dt = datetime.combine(request.date, time.fromisoformat(request.depart_at), tzinfo=KST)
        pairs: list[tuple[tuple[float, float], Library]] = []
        for _, cand in picks:
            pos = origin
            for lb in cand.order:
                if (pos, lb.id) not in {(a, b.id) for a, b in pairs}:
                    pairs.append((pos, lb))
                pos = (lb.lat, lb.lng)
        with ThreadPoolExecutor(max_workers=min(8, len(pairs)), thread_name_prefix="route") as ex:
            got = list(ex.map(lambda ab: self.router.leg(ab[0], (ab[1].lat, ab[1].lng), request.transport, depart_dt),
                              pairs))
        real = {(a, b.id): lg for (a, b), lg in zip(pairs, got)}
        ctx = SolveContext(request=request, capacity=self._capacity(request))
        out = []
        for pid, cand in picks:
            pos, t, legs, arrivals, travel = origin, hhmm_to_min(request.depart_at), [], [], 0
            for lb in cand.order:
                lg = real[(pos, lb.id)]
                window = cand.statuses[lb.id].loan_window
                arrive = t + lg.minutes
                if window is not None:
                    arrive = max(arrive, hhmm_to_min(window[0]))
                legs.append(lg)
                arrivals.append(arrive)
                travel += lg.minutes
                t = arrive + STAY_MIN
                pos = (lb.lat, lb.lng)
            new = Candidate(order=cand.order, legs=legs, arrivals=arrivals, assignment=cand.assignment,
                            travel_min=travel, statuses=cand.statuses)
            failed, why = self.registry.first_failure(new, ctx)
            out.append((pid, new, f"실제 경로로 다시 재 보니 {why}" if failed else None))
        return out

    def _plan(self, pid: str, cand: Candidate, works: list[Work], request: BookRequest,
              note: str | None = None) -> Plan:
        by_lib: dict[str, list[VisitBook]] = {lb.id: [] for lb in cand.order}
        for w in works:
            if w.work_id in cand.assignment:
                lid, isbn = cand.assignment[w.work_id]
                by_lib[lid].append(VisitBook(work_id=w.work_id, isbn=isbn))
        visits, prev_leave = [], hhmm_to_min(request.depart_at)
        for lb, lg, t in zip(cand.order, cand.legs, cand.arrivals):
            visits.append(Visit(library_id=lb.id, library_name=lb.name, arrive_at=min_to_hhmm(t), mode=lg.mode,
                                leg_min=lg.minutes, books=by_lib[lb.id], leg_source=lg.source,
                                wait_min=t - (prev_leave + lg.minutes)))
            prev_leave = t + STAY_MIN
        reasons = [f"{lb.name}에서 {len(by_lib[lb.id])}권" for lb in cand.order]
        reasons.append(f"이동 합계 {cand.travel_min}분 (편도, 체류 제외)")
        warnings: list[str] = [note] if note else []
        for lb in cand.order:
            for wmsg in cand.statuses[lb.id].warnings:
                msg = f"{lb.name}: {wmsg}"
                if msg not in warnings:
                    warnings.append(msg)
        return Plan(
            plan_id=pid, label=LABELS[pid], signature=plan_signature(visits), visits=visits,
            books_got=cand.books,
            books_missing=[w.work_id for w in works if w.work_id not in cand.assignment],
            travel_min=cand.travel_min, reasons=reasons, warnings=warnings, radius_km=request.radius_km,
        )

    @staticmethod
    def _pick(ranked: list[Candidate]) -> list[tuple[str, Candidate]]:
        if not ranked:
            return []
        a = ranked[0]
        picks = [("A", a)]
        singles = [c for c in ranked if len(c.order) == 1]
        if singles:
            b = min(singles, key=lambda c: (-c.books, c.travel_min, c.ids))
            if b.ids != a.ids:
                picks.append(("B", b))
        floor = math.ceil(a.books / 2)
        pool = [c for c in ranked if c.books >= floor]
        c = min(pool, key=lambda c: (c.travel_min, -c.books, len(c.order), c.ids))
        if all(c.ids != p.ids for _, p in picks):
            picks.append(("C", c))
        return picks

    def _missing(self, works: list[Work], best: Candidate | None, core: _Core,
                 avail: dict[tuple[str, str], Availability]) -> list[MissingBook]:
        got = best.assignment if best else {}
        name = {lb.id: lb.name for lb in core.open_libs + [lb for lb, _ in core.closed]}
        out: list[MissingBook] = []
        for w in works:
            if w.work_id in got:
                continue
            open_ok = [lb.id for lb in core.open_libs if self._borrowable_isbn(w, lb.id, avail)]
            closed_ok = [lb.id for lb, _ in core.closed if self._borrowable_isbn(w, lb.id, avail)]
            held = [lb.id for lb in core.open_libs + [lb for lb, _ in core.closed] if self._held(w, lb.id, avail)]
            if not open_ok and closed_ok:
                cause, libs = "closed_only", closed_ok
                detail = ", ".join(name[i] for i in libs) + "에만 대출 가능한데 그날 휴관·휴실"
            elif not open_ok and not closed_ok and held:
                cause, libs = "on_loan", held
                detail = ", ".join(name[i] for i in libs) + " 소장, 모두 대출 중"
            elif open_ok:
                cause, libs = "capacity", open_ok
                detail = "대출 한도·방문 수·시간 제약으로 이번 안에 넣지 못함"
            else:
                cause, libs, detail = "not_held", [], "반경 안 도서관에 소장 없음"
            out.append(MissingBook(work_id=w.work_id, cause=cause, detail=detail, library_ids=libs))
        return out

    def _excluded(self, works: list[Work], core: _Core, avail) -> list[Excluded]:
        items: list[Excluded] = []
        for lb, st in core.closed:
            items.append(Excluded(
                library_id=lb.id, library_name=lb.name, reason="; ".join(st.reasons) or "대출 불가",
                source_url=st.source_urls[0] if st.source_urls else None,
                works_held=[w.work_id for w in works if self._held(w, lb.id, avail)],
            ))
        for lb in core.user_excluded:
            items.append(Excluded(
                library_id=lb.id, library_name=lb.name, reason="사용자가 제외한 도서관",
                works_held=[w.work_id for w in works if self._held(w, lb.id, avail)],
            ))
        return sorted(items, key=lambda e: (core.dist[e.library_id], e.library_id))

    def solve(
        self,
        request: BookRequest,
        works: list[Work],
        libraries: list[Library],
        availability_fn: AvailabilityFn,
        *,
        data_as_of: date | None = None,
        calls_today: Callable[[], int] | None = None,
        disambiguation: list[Disambiguation] | None = None,
        probe_fn: Callable[[float, list[str]], list[Availability]] | None = None,
    ) -> PlanSet:
        availability = availability_fn(request.radius_km)
        avail = {(a.library_id, a.isbn): a for a in availability}
        core = self._core(request, works, libraries, availability)
        picks = self._pick(core.ranked)
        plans = [self._plan(pid, cand, works, request, note) for pid, cand, note in self._refine(picks, request)]
        best = picks[0][1] if picks else None
        warnings: list[str] = []
        no_plan: list[str] = []
        if works and not plans:
            no_plan = self._no_plan_reasons(request, works, libraries, availability, core)
        if len(core.in_radius) > MAX_CANDIDATES:
            warnings.append(f"반경 {request.radius_km:g}km 안 도서관 {len(core.in_radius)}곳 중 가까운 "
                            f"{MAX_CANDIDATES}곳만 살폈습니다")

        suggestion = None
        got = best.books if best else 0
        missing = self._missing(works, best, core, avail)
        # 못 빌린 이유가 휴관·대출 중·소장 없음뿐이면, 더 빌리려면 그 책이 새로 닿는 열린 도서관에 있어야 한다.
        # 그래서 그 책들만 먼저 넓은 반경에서 찾아보고(호출 적음), 있을 때만 전체를 다시 계산한다. 결과는 같다.
        missing_ids = [m.work_id for m in missing]
        can_probe = probe_fn is not None and missing_ids and all(m.cause != "capacity" for m in missing)
        if works and got < len(works):
            for r in EXPANSION_RADII:
                if r <= request.radius_km:
                    continue
                if calls_today is not None and calls_today() > expansion_call_limit():
                    warnings.append("오늘 도서관 정보나루 조회가 많아 반경 넓히기 제안을 생략했습니다")
                    break
                wider = request.model_copy(update={"radius_km": r})
                if can_probe and not self._ring_has(wider, request.radius_km, missing_ids, works, libraries,
                                                    probe_fn(r, missing_ids)):
                    continue
                core_r = self._core(wider, works, libraries, availability_fn(r))
                if core_r.ranked and core_r.ranked[0].books > got:
                    top = core_r.ranked[0]
                    suggestion = RadiusSuggestion(
                        radius_km=r, extra_books=top.books - got,
                        library_ids=[i for i in top.ids if core_r.dist[i] > request.radius_km + 1e-9],
                    )
                    break

        return PlanSet(
            request=request,
            plans=plans,
            missing=missing,
            excluded=self._excluded(works, core, avail),
            radius_suggestion=suggestion,
            disambiguation=disambiguation or None,
            data_as_of=data_as_of,
            warnings=warnings,
            no_plan_reasons=no_plan,
        )

    def _ring_has(self, wider: BookRequest, inner_r: float, missing_ids: list[str], works: list[Work],
                  libraries: list[Library], sub: list[Availability]) -> bool:
        """넓힌 반경에서 새로 닿는(안쪽 반경 밖) 그날 열린 도서관에 못 빌린 책이 대출 가능한지."""
        origin = (wider.origin.lat, wider.origin.lng)
        excluded = {c.library_id for c in wider.constraints if c.type == "exclude"}
        avail = {(a.library_id, a.isbn): a for a in sub}
        want = [w for w in works if w.work_id in set(missing_ids)]
        ring = sorted((lb for lb in libraries if lb.in_scope and lb.id not in excluded
                       and inner_r + 1e-9 < haversine_km(origin, (lb.lat, lb.lng)) <= wider.radius_km + 1e-9),
                      key=lambda lb: lb.id)
        for lb in ring:
            if any(self._borrowable_isbn(w, lb.id, avail) for w in want) and                     self.resolver.status(lb, wider.date).borrowable:
                return True
        return False

    def _no_plan_reasons(self, request: BookRequest, works: list[Work], libraries: list[Library],
                         availability: list[Availability], core: _Core) -> list[str]:
        """안이 0개일 때 이유 (고정 순서): 지정 도서관 문제 → 열린 곳 없음 → 시간·이동 제약 → 완화 안내."""
        from .format import _topic, reason_display  # 표시 문구만 빌려 쓴다 (format은 solver를 import하지 않음)

        by_id = {lb.id: lb for lb in libraries}
        considered = {lb.id for lb in core.considered}
        useful = {lb.id for lb in core.useful}
        out: list[str] = []
        named = list(dict.fromkeys(request.visit_order + [c.library_id for c in request.constraints
                                                            if c.type == "must_visit"]))
        for lid in named:
            lb = by_id.get(lid)
            if lb is None:
                continue
            name = lb.name + _topic(lb.std_name)
            d = core.dist.get(lid, 0.0)
            if d > request.radius_km + 1e-9:
                out.append(f"{name} 반경 {request.radius_km:g}km 밖입니다 ({d:.1f}km).")
            elif lid not in considered:
                out.append(f"{name} 가까운 {MAX_CANDIDATES}곳에 들지 않아 살피지 못했습니다.")
            elif not core.statuses[lid].borrowable:
                why = reason_display("; ".join(core.statuses[lid].reasons)) or "대출 불가"
                out.append(f"{name} 이날 빌릴 수 없습니다 — {why}.")
            elif lid not in useful:
                out.append(f"{lb.name}에는 지금 빌릴 수 있는 책이 없습니다 (소장했어도 모두 대출 중).")
        if not core.in_radius and not core.closed:
            out.append(f"반경 {request.radius_km:g}km 안에 경기도 공공도서관이 없습니다.")
        elif not core.open_libs:
            out.append(f"반경 {request.radius_km:g}km 안에 이날 대출할 수 있는 도서관이 없습니다.")
        elif not core.useful:
            out.append(f"반경 {request.radius_km:g}km 안 열린 도서관에 빌릴 수 있는 책이 없습니다.")
        elif not named or not out:
            if core.rejects.get("loan_window"):
                latest = max(core.useful, key=lambda lb: (hhmm_to_min(core.statuses[lb.id].loan_window[1]), lb.id))
                close = core.statuses[latest.id].loan_window[1]
                out.append(f"출발 {request.depart_at}에는 자료실 마감 전에 닿을 곳이 없습니다 (가장 늦게 닫는 곳: "
                           f"{latest.name} {close}, 마감 {CLOSE_MARGIN_MIN}분 전까지 도착해야 합니다).")
            if core.rejects.get("max_travel_min"):
                near = min(core.useful, key=lambda lb: (core.first_legs[lb.id].minutes, lb.id))
                out.append(f"이동 {request.max_travel_min}분 안에 갈 수 있는 곳이 없습니다 (가장 가까운 곳: "
                           f"{near.name} {core.first_legs[near.id].minutes}분).")
            if core.rejects.get("finish_by"):
                out.append(f"{request.finish_by}까지 도착할 수 있는 곳이 없습니다.")
            if not out and named and core.rejects.get("idle_visit"):
                names = "·".join(by_id[x].name for x in named if x in by_id)
                last = names[-1]
                obj = "을" if "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 else "를"
                out.append(f"{names}{obj} 모두 들르면 그중 한 곳에서는 빌릴 책이 남지 않습니다 "
                           f"(찾는 책을 다른 곳에서 이미 다 빌릴 수 있음).")
        if named:
            relaxed = request.model_copy(update={
                "visit_order": [], "constraints": [c for c in request.constraints if c.type != "must_visit"]})
            core_r = self._core(relaxed, works, libraries, availability)
            if core_r.ranked:
                out.append(f"순서·필수 방문 지정을 빼면 {core_r.ranked[0].books}권을 빌릴 수 있습니다.")
        if not out:
            out.append("조건을 모두 만족하는 조합이 없습니다. 반경·방문 수·이동 시간 상한을 넓혀 보세요.")
        return out
