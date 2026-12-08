"""T09 솔버 테스트 (D13). 목업 행렬은 decisions.md D15."""
from datetime import date

import pytest

from bookexp.closures.resolver import RegularOnlyResolver, Resolver, load_closures
from bookexp.config import FIXTURES
from bookexp.solver import ConstraintRegistry, Solver, assign_lexicographic, default_registry
from bookexp.router import StraightLineRouter
from mockdata import AS_OF, availability_fn, libraries, origin, request, work_id, works

EVENTS, COVERAGE = load_closures([FIXTURES / "closures" / "pg_2026-12.json"])


def solve(req, resolver=None, registry=None, titles=None, **kw):
    o = (req.origin.lat, req.origin.lng)
    solver = Solver(StraightLineRouter(), resolver or Resolver(EVENTS, COVERAGE), registry or default_registry())
    return solver.solve(req, works(titles), libraries(), availability_fn(o), data_as_of=AS_OF, **kw)


def visits(plan):
    return [v.library_id for v in plan.visits]


# ── 배정 ────────────────────────────────────────────────────────────


def test_assign_prefers_earlier_library_for_earlier_work():
    assert assign_lexicographic([[0, 1], [0, 1]], [2, 2]) == [0, 0]
    assert assign_lexicographic([[0, 1], [0]], [1, 1]) == [1, 0]  # 최대 2권을 지키며 앞 작품을 뒤로
    assert assign_lexicographic([[0], [0], [0]], [2]) == [0, 0, None]
    assert assign_lexicographic([[], [1]], [1, 1]) == [None, 1]


# ── 시나리오 (D15 기대값) ──────────────────────────────────────────


def test_s1_wednesday_three_plans():
    ps = solve(request("2026-12-16"))
    a, b, c = ps.plans
    assert (a.plan_id, a.books_got, sorted(visits(a))) == ("A", 4, ["sn-cpg", "sn-pg"])
    assert (b.plan_id, b.books_got, visits(b)) == ("B", 3, ["sn-pg"])
    assert (c.plan_id, c.books_got, visits(c)) == ("C", 2, ["sn-cpg"])
    assert [(m.work_id, m.cause) for m in ps.missing] == [(work_id("불편한 편의점"), "on_loan")]
    assert ps.excluded == []
    assert ps.radius_suggestion.radius_km == 5.0 and ps.radius_suggestion.extra_books == 1
    assert ps.radius_suggestion.library_ids == ["sn-uj"]
    assert ps.data_as_of == AS_OF and a.travel_min <= 40


def test_s2_friday_pangyo_rooms_closed():
    """핵심 장면: 판교(공지상 자료실 휴실)·서현(정기 휴관) 제외, 어린 왕자는 closed_only."""
    ps = solve(request("2026-12-18"))
    ex = {e.library_id: e for e in ps.excluded}
    assert set(ex) == {"sn-pg", "sn-sh"}
    assert ex["sn-pg"].reason == "자료실 휴실(공지)" and ex["sn-pg"].source_url
    assert work_id("어린 왕자") in ex["sn-pg"].works_held
    assert ex["sn-sh"].reason == "정기 휴관: 셋째 주 금요일 휴관"
    causes = {m.work_id: m.cause for m in ps.missing}
    assert causes[work_id("어린 왕자")] == "closed_only"
    assert ps.plans[0].books_got == 3
    for p in ps.plans:
        assert "sn-pg" not in visits(p) and "sn-sh" not in visits(p)


def test_s2_without_notices_would_send_to_pangyo():
    """공지를 안 보면 판교로 보낸다 — 공지 수집이 필요한 이유."""
    ps = solve(request("2026-12-18"), resolver=RegularOnlyResolver())
    assert "sn-pg" in visits(ps.plans[0])


def test_must_visit_plugin():
    req = request("2026-12-16", constraints=[{"type": "must_visit", "library_id": "sn-ct"}])
    ps = solve(req)
    assert ps.plans and all("sn-ct" in visits(p) for p in ps.plans)


def test_exclude_constraint():
    req = request("2026-12-16", constraints=[{"type": "exclude", "library_id": "sn-pg"}])
    ps = solve(req)
    assert all("sn-pg" not in visits(p) for p in ps.plans)
    assert any(e.library_id == "sn-pg" and e.reason == "사용자가 제외한 도서관" for e in ps.excluded)


def test_one_library_only():
    ps = solve(request("2026-12-16", max_libraries=1))
    assert all(len(p.visits) == 1 for p in ps.plans)
    assert ps.plans[0].books_got == 3


def test_tight_travel_limit():
    ps = solve(request("2026-12-16", max_travel_min=16))  # 도보 16분 (D30: 도보 20분 이하면 도보)
    assert all(p.travel_min <= 16 for p in ps.plans)
    assert visits(ps.plans[0]) == ["sn-cpg"]


def test_late_departure_misses_loan_window():
    ps = solve(request("2026-12-16", depart_at="17:50"))
    assert ps.plans == []
    assert {m.cause for m in ps.missing} <= {"capacity", "on_loan"}


def test_loan_limit_respected():
    ps = solve(request("2026-12-16"))
    libs = {lb.id: lb for lb in libraries()}
    for p in ps.plans:
        for v in p.visits:
            assert len(v.books) <= libs[v.library_id].loan_limit


def test_custom_constraint_plugin():
    class NoTransit:
        name = "no_transit"

        def check(self, cand, ctx):
            ok = all(lg.mode == "walk" for lg in cand.legs)
            return ok, "" if ok else "대중교통 불가"

    reg = default_registry()
    reg.register(NoTransit())
    assert "no_transit" in reg.names
    ps = solve(request("2026-12-16"), registry=reg)
    assert all(v.mode == "walk" for p in ps.plans for v in p.visits)


def test_empty_registry_still_deterministic():
    ps1 = solve(request("2026-12-16"), registry=ConstraintRegistry())
    ps2 = solve(request("2026-12-16"), registry=ConstraintRegistry())
    assert ps1 == ps2


@pytest.mark.parametrize("day", ["2026-12-16", "2026-12-18"])
def test_same_input_same_output_10_times(day):
    first = solve(request(day)).model_dump_json()
    for _ in range(9):
        assert solve(request(day)).model_dump_json() == first


def test_expansion_skipped_when_calls_high():
    ps = solve(request("2026-12-16"), calls_today=lambda: 301)
    assert ps.radius_suggestion is None
    assert any("반경 넓히기 제안을 생략" in w for w in ps.warnings)


def test_no_books():
    o = origin()
    ps = Solver(StraightLineRouter(), RegularOnlyResolver()).solve(
        request("2026-12-16"), [], libraries(), availability_fn((o["lat"], o["lng"])))
    assert ps.plans == [] and ps.missing == []


# ── 안이 0개일 때 이유 (R3) ─────────────────────────────────────────


def test_no_plan_reason_closed_library_in_visit_order():
    ps = solve(request("2026-12-18", visit_order=["sn-pg"]))
    assert ps.plans == []
    assert ps.no_plan_reasons[0].startswith("판교도서관은 이날 빌릴 수 없습니다 — ")
    assert ps.no_plan_reasons[-1].startswith("순서·필수 방문 지정을 빼면 ") and "권을 빌릴 수 있습니다" in ps.no_plan_reasons[-1]


def test_no_plan_reason_outside_radius():
    ps = solve(request("2026-12-16", constraints=[{"type": "must_visit", "library_id": "sn-gm"}]))
    if not ps.plans:  # 구미도서관이 반경 3km 밖이면
        assert any("반경 3km 밖입니다" in r for r in ps.no_plan_reasons)


def test_no_plan_reason_late_departure_and_travel_limit():
    late = solve(request("2026-12-16", depart_at="21:50"))
    assert late.plans == [] and any(r.startswith("출발 21:50에는 자료실 마감 전에 닿을 곳이 없습니다") for r in late.no_plan_reasons)
    tight = solve(request("2026-12-16", max_travel_min=10))
    assert tight.plans == [] and any(r.startswith("이동 10분 안에 갈 수 있는 곳이 없습니다") for r in tight.no_plan_reasons)
    # 같은 입력 10회 동일
    assert all(solve(request("2026-12-16", depart_at="21:50")).no_plan_reasons == late.no_plan_reasons for _ in range(10))


def test_plans_exist_means_no_reasons():
    assert solve(request("2026-12-16")).no_plan_reasons == []


@pytest.mark.parametrize("day, kw", [("2026-12-16", {}), ("2026-12-18", {}), ("2026-12-16", {"max_libraries": 1}),
                                     ("2026-12-18", {"max_libraries": 1, "radius_km": 1.0}),
                                     ("2026-12-16", {"radius_km": 1.0})])
def test_expansion_probe_gives_same_result(day, kw):
    """못 빌린 책만 먼저 찾아보는 반경 확장 미리 보기는 결과를 바꾸지 않는다 (호출만 줄인다)."""
    req = request(day, **kw)
    o = (req.origin.lat, req.origin.lng)
    fn = availability_fn(o)
    calls = []

    def probe(r, ids):
        calls.append((r, tuple(ids)))
        wanted = {w.work_id: set(w.isbns) for w in works() if w.work_id in ids}
        return [a for a in fn(r) if any(a.isbn in s for s in wanted.values())]

    solver = Solver(StraightLineRouter(), Resolver(EVENTS, COVERAGE))
    plain = solver.solve(req, works(), libraries(), fn, data_as_of=AS_OF)
    probed = solver.solve(req, works(), libraries(), fn, data_as_of=AS_OF, probe_fn=probe)
    assert probed == plain


def test_no_plan_reason_forced_visit_left_idle():
    """지정한 두 곳 모두 열려 있어도, 한 곳에서 다 빌리면 다른 곳은 빈손 방문 → 그 이유를 말한다."""
    from mockdata import BOOKS

    t = [BOOKS[0][0]]
    ps = solve(request("2026-12-16", titles=t, visit_order=["sn-cpg", "sn-pg"], radius_km=5.0), titles=t)
    assert ps.plans == []
    assert ps.no_plan_reasons[0] == ("판교어린이도서관·판교도서관을 모두 들르면 그중 한 곳에서는 빌릴 책이 남지 않습니다 "
                                     "(찾는 책을 다른 곳에서 이미 다 빌릴 수 있음).")
    assert ps.no_plan_reasons[-1] == "순서·필수 방문 지정을 빼면 1권을 빌릴 수 있습니다."



def test_search_with_estimate_then_refine_picked_plans_only():
    """탐색은 추정(search_router), 고른 안만 실제 경로(router)로 다시 잰다. 다시 잰 안이 제약에 걸리면 경고."""
    from bookexp.router import Leg

    class Real(StraightLineRouter):  # '실제 경로': 추정 + 1분, 출처 kakao
        def __init__(self):
            self.calls = []

        def leg(self, a, b, modes, depart=None):
            self.calls.append((a, b))
            lg = super().leg(a, b, modes, depart)
            return Leg(lg.mode, lg.minutes + 1, lg.distance_km, "kakao")

    req = request("2026-12-16")
    o = (req.origin.lat, req.origin.lng)
    real = Real()
    base = solve(req)
    ps = Solver(real, Resolver(EVENTS, COVERAGE), search_router=StraightLineRouter()).solve(
        req, works(None), libraries(), availability_fn(o), data_as_of=AS_OF)
    assert [visits(p) for p in ps.plans] == [visits(p) for p in base.plans]  # 고르는 안은 같다
    for p0, p1 in zip(base.plans, ps.plans):
        assert [v.leg_min + 1 for v in p0.visits] == [v.leg_min for v in p1.visits]
        assert p1.travel_min == p0.travel_min + len(p0.visits)
        assert all(v.leg_source == "kakao" for v in p1.visits)
    assert len(real.calls) <= sum(len(p.visits) for p in ps.plans)  # 탐색 구간은 실제 경로로 재지 않는다

    tight = req.model_copy(update={"max_travel_min": base.plans[0].travel_min})  # 1분씩 늘면 한도 초과
    ps2 = Solver(Real(), Resolver(EVENTS, COVERAGE), search_router=StraightLineRouter()).solve(
        tight, works(None), libraries(), availability_fn(o), data_as_of=AS_OF)
    assert any(w.startswith("실제 경로로 다시 재 보니 이동") for w in ps2.plans[0].warnings)
