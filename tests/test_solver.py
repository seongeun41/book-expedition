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
    ps = solve(request("2026-12-16", max_travel_min=15))
    assert all(p.travel_min <= 15 for p in ps.plans)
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
    ps = solve(request("2026-12-16"), calls_today=lambda: 401)
    assert ps.radius_suggestion is None
    assert any("반경 확장 제안을 생략" in w for w in ps.warnings)


def test_no_books():
    o = origin()
    ps = Solver(StraightLineRouter(), RegularOnlyResolver()).solve(
        request("2026-12-16"), [], libraries(), availability_fn((o["lat"], o["lng"])))
    assert ps.plans == [] and ps.missing == []
