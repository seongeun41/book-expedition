"""T17 MCP 서버: 시나리오 5개를 MCP 도구 호출로 실행하고 기대 행동을 확인한다 (목업 모드)."""
import asyncio
import json
import pathlib
from datetime import datetime

import pytest
from mcp import Client

from bookexp import server
from bookexp.service import TripService, load_runtime

ROOT = pathlib.Path(__file__).resolve().parent
SCENARIOS = sorted((ROOT / "scenarios").glob("s*.json"))


@pytest.fixture
def use_fixture(tmp_path):
    def install(now: datetime):
        server.set_service(TripService(load_runtime("fixture", clock=lambda: now, cache_dir=tmp_path)))

    yield install
    server.set_service(None)


def call(name: str, args: dict):
    async def go():
        async with Client(server.mcp) as client:
            return await client.call_tool(name, args)

    return asyncio.run(go())


def scenario_args(req: dict) -> dict:
    args = {k: req[k] for k in ("books", "origin", "date") if k in req}
    for k in ("depart_at", "finish_by", "radius_km", "max_libraries", "max_travel_min", "transport", "cards"):
        if k in req:
            args[k] = req[k]
    cons = req.get("constraints", [])
    if cons:
        args["must_visit"] = [c["library_id"] for c in cons if c["type"] == "must_visit"]
        args["exclude"] = [c["library_id"] for c in cons if c["type"] == "exclude"]
    return args


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_scenarios_via_mcp(path, use_fixture):
    sc = json.loads(path.read_text(encoding="utf-8"))
    use_fixture(datetime.fromisoformat(sc["now"]))
    res = call("plan_library_trip", scenario_args(sc["request"]))
    assert not res.is_error, res.content
    out = res.structured_content
    ps, exp = out["planset"], sc["expect"]
    title = {wid: w["display"]["title"] for wid, w in out["works"].items()}
    assert out["text"]
    if "min_plans" in exp:
        assert len(ps["plans"]) >= exp["min_plans"]
    excluded = {e["library_id"] for e in ps["excluded"]}
    assert set(exp.get("excluded_include", [])) <= excluded
    closed_only = {title[m["work_id"]] for m in ps["missing"] if m["cause"] == "closed_only"}
    assert set(exp.get("closed_only_titles", [])) <= closed_only
    queries = {d["query"] for d in ps.get("disambiguation") or []}
    assert set(exp.get("disambiguation_queries", [])) <= queries
    if "all_plans_visit" in exp:
        assert ps["plans"] and all(exp["all_plans_visit"] in [v["library_id"] for v in p["visits"]]
                                   for p in ps["plans"])
    if exp.get("radius_suggestion"):
        assert ps["radius_suggestion"]
    # 같은 입력을 다시 부르면 같은 결과 (캐시 재사용)
    again = call("plan_library_trip", scenario_args(sc["request"])).structured_content
    assert again == out


def test_list_tools():
    async def go():
        async with Client(server.mcp) as client:
            return await client.list_tools()

    names = {t.name for t in asyncio.run(go()).tools}
    assert {"resolve_books", "plan_library_trip", "expand_radius", "get_library_status", "list_libraries"} <= names


def test_library_status_tool(use_fixture):
    use_fixture(datetime.fromisoformat("2026-12-17T08:00:00+09:00"))
    out = call("get_library_status", {"library_id": "sn-pg", "date": "2026-12-18"}).structured_content
    assert out["borrowable"] is False and out["library_name"] == "판교도서관"
    assert out["source_urls"]


def test_resolve_books_tool(use_fixture):
    use_fixture(datetime.fromisoformat("2026-12-16T08:00:00+09:00"))
    out = call("resolve_books", {"titles": ["구름빵", "모모"]}).structured_content
    assert [w["display"]["title"] for w in out["works"]] == ["구름빵"]
    assert [d["query"] for d in out["disambiguation"]] == ["모모"]


def test_expand_radius_tool(use_fixture):
    use_fixture(datetime.fromisoformat("2026-12-16T08:00:00+09:00"))
    books = ["구름빵", "어린 왕자", "아몬드", "긴긴밤", "불편한 편의점"]
    base = {"books": books, "origin": "판교아지트", "date": "2026-12-16", "depart_at": "10:00"}
    narrow = call("plan_library_trip", base).structured_content["planset"]
    wide = call("expand_radius", {**base, "radius_km": 5.0}).structured_content["planset"]
    assert wide["request"]["radius_km"] == 5.0
    assert wide["plans"][0]["books_got"] == narrow["plans"][0]["books_got"] + narrow["radius_suggestion"]["extra_books"]


def test_list_libraries_by_distance(use_fixture):
    use_fixture(datetime.fromisoformat("2026-12-16T08:00:00+09:00"))
    rows = call("list_libraries", {"origin": "판교아지트"}).structured_content["libraries"]
    assert rows[0]["library_id"] == "sn-cpg" and len(rows) == 19


def test_unknown_origin_is_tool_error(use_fixture):
    use_fixture(datetime.fromisoformat("2026-12-16T08:00:00+09:00"))
    res = call("plan_library_trip", {"books": ["구름빵"], "origin": "없는곳", "date": "2026-12-16"})
    assert res.is_error and "출발지" in res.content[0].text


def test_plan_has_share_payload(use_fixture):
    use_fixture(datetime.fromisoformat("2026-12-16T08:00:00+09:00"))
    out = call("plan_library_trip", {"books": ["구름빵", "어린 왕자", "아몬드"], "origin": "판교아지트",
                                     "date": "2026-12-16", "depart_at": "10:00"}).structured_content
    share = out["share"]
    assert [s["plan_id"] for s in share] == [p["plan_id"] for p in out["planset"]["plans"]]
    for s in share:
        assert 0 < len(s["memo"]) <= 200
        assert s["calendar_events"] and all({"title", "date"} <= set(e) for e in s["calendar_events"])


def test_http_options_from_env():
    opts = server.http_options({"BOOKEXP_HOST": "0.0.0.0", "BOOKEXP_PORT": "8000", "BOOKEXP_ALLOWED_HOSTS": "bookexp.example.com"})
    assert (opts["host"], opts["port"], opts["stateless_http"]) == ("0.0.0.0", 8000, True)
    ts = opts["transport_security"]
    assert ts.enable_dns_rebinding_protection and ts.allowed_hosts == ["bookexp.example.com"]
    assert "transport_security" not in server.http_options({})


def test_live_runtime_uses_public_data_only():
    """D26: live 모드는 홈페이지 휴관 대장을 기본으로 읽지 않는다 (도서관 승낙 뒤 closures_dir로만)."""
    from bookexp.service import LIBRARY_HOURS, OFFICIAL_NOTE, PATHS, apply_hours

    assert PATHS["live"].closures_dir is None
    assert "경기데이터드림" in OFFICIAL_NOTE and "임시 휴관" in OFFICIAL_NOTE
    if LIBRARY_HOURS.exists():  # 네트워크 없이 산출물 파일만 본다
        from bookexp.models import Library

        libs = [Library(id="sn-sn", std_name="수내도서관", std_type="공공도서관", region="경기도 성남시", lat=0, lng=0),
                Library(id="sn-pg", std_name="판교도서관", std_type="공공도서관", region="경기도 성남시", lat=0, lng=0)]
        got = {lb.id: lb for lb in apply_hours(libs, LIBRARY_HOURS)}
        assert got["sn-pg"].rooms_closed_weekdays == ["금"] and got["sn-pg"].rooms_rest_known
        assert got["sn-pg"].hours_source == "경기데이터드림" and got["sn-sn"].hours_source == "도서관 정보나루"
        assert got["sn-sn"].rooms_rest_known is False and got["sn-sn"].loan_hours is not None


S1_REQ = {"books": ["구름빵", "어린 왕자", "아몬드", "긴긴밤", "불편한 편의점"], "origin": "판교아지트",
          "date": "2026-12-16", "depart_at": "10:00"}


def test_visit_order_by_name_reorders_and_chains_legs(use_fixture):
    use_fixture(datetime.fromisoformat("2026-12-16T08:00:00+09:00"))
    base = call("plan_library_trip", S1_REQ).structured_content
    first = [v["library_name"] for v in base["planset"]["plans"][0]["visits"]]
    assert len(first) == 2
    res = call("plan_library_trip", {**S1_REQ, "visit_order": first[::-1]}).structured_content
    plans = res["planset"]["plans"]
    assert plans and all([v["library_name"] for v in p["visits"]] == first[::-1] for p in plans)
    a = plans[0]["visits"]
    # 다음 도착 = 앞 도착 + 머무는 20분 + 다음 구간 (출발지에서 다시 재지 않는다)
    hm = lambda s: int(s[:2]) * 60 + int(s[3:])  # noqa: E731
    assert hm(a[1]["arrive_at"]) == hm(a[0]["arrive_at"]) + 20 + a[1]["leg_min"]
    assert f"({first[1]}에서 " in res["text"]
    legs = res["share"][0]["route_legs"]
    assert legs[0]["from"]["name"] == "판교아지트" and legs[1]["from"]["name"] == first[1]


def test_transport_car_and_header(use_fixture):
    use_fixture(datetime.fromisoformat("2026-12-16T08:00:00+09:00"))
    res = call("plan_library_trip", {**S1_REQ, "transport": ["car"]}).structured_content
    assert all(v["mode"] == "car" and v["leg_source"] == "estimate"
               for p in res["planset"]["plans"] for v in p["visits"])
    assert res["text"].splitlines()[0].endswith("· 자동차")
    assert "자동차 시간은 직선거리 기반 추정입니다." in res["text"]
    bike = call("plan_library_trip", {**S1_REQ, "transport": ["walk", "bike"]}).structured_content
    assert {v["mode"] for p in bike["planset"]["plans"] for v in p["visits"]} <= {"walk", "bike"}


def test_ambiguous_or_unknown_library_name_is_tool_error(use_fixture):
    use_fixture(datetime.fromisoformat("2026-12-16T08:00:00+09:00"))
    res = call("plan_library_trip", {**S1_REQ, "visit_order": ["어린이"]})
    assert res.is_error and "여러 곳" in res.content[0].text and "판교어린이도서관" in res.content[0].text
    res = call("plan_library_trip", {**S1_REQ, "must_visit": ["없는도서관"]})
    assert res.is_error and "모르는 도서관" in res.content[0].text
    ok = call("plan_library_trip", {**S1_REQ, "must_visit": ["중앙"]}).structured_content
    assert all("sn-ct" in [v["library_id"] for v in p["visits"]] for p in ok["planset"]["plans"])


# ── R1·R4·R12 ─────────────────────────────────────────────────────


def test_live_origin_presets_exist():
    from bookexp.service import PATHS
    import json as _json

    data = _json.loads(PATHS["live"].origins.read_text(encoding="utf-8"))["origins"]
    assert {"판교아지트", "판교역", "정자역", "서현역"} <= set(data)
    assert "_mock" not in PATHS["live"].origins.read_text(encoding="utf-8")


@pytest.mark.parametrize("args, want", [
    ({"books": []}, "한 권 이상"),
    ({"books": [f"책{i}" for i in range(9)]}, "8권까지"),
    ({"date": "12/18"}, "YYYY-MM-DD"),
    ({"radius_km": 15}, "반경은 1~10km"),
    ({"depart_at": "25:00"}, "HH:MM"),
    ({"transport": ["bus"]}, "walk(도보)"),
    ({"max_libraries": 5}, "1~3곳"),
    ({"cards": 9}, "1~4장"),
    ({"origin": "강남역"}, "좌표를 모릅니다"),
])
def test_input_errors_are_korean_one_liners(use_fixture, args, want):
    use_fixture(datetime.fromisoformat("2026-12-16T08:00:00+09:00"))
    res = call("plan_library_trip", {**S1_REQ, **args})
    text = res.content[0].text
    assert res.is_error and want in text
    for bad in ("validation error", "pydantic", "isoformat", "Value error", "http"):
        assert bad not in text


def test_library_status_by_name_and_bad_date(use_fixture):
    use_fixture(datetime.fromisoformat("2026-12-17T08:00:00+09:00"))
    out = call("get_library_status", {"library_id": "판교도서관", "date": "2026-12-18"}).structured_content
    assert out["library_id"] == "sn-pg" and out["borrowable"] is False
    bad = call("get_library_status", {"library_id": "판교도서관", "date": "12/18"})
    assert bad.is_error and "YYYY-MM-DD" in bad.content[0].text


def test_no_plan_text_gives_reason(use_fixture):
    use_fixture(datetime.fromisoformat("2026-12-17T08:00:00+09:00"))
    res = call("plan_library_trip", {**S1_REQ, "date": "2026-12-18", "visit_order": ["판교도서관"]}).structured_content
    assert res["planset"]["plans"] == []
    assert "- 판교도서관은 이날 빌릴 수 없습니다 — " in res["text"]
    assert "대출 한도·방문 수·시간 때문에" not in res["text"]


def test_service_reloads_when_data_file_changes(monkeypatch, tmp_path):
    made = []
    monkeypatch.setattr(server, "load_runtime", lambda: made.append(1) or object())
    monkeypatch.setattr(server, "TripService", lambda rt: ("svc", len(made)))
    stamp = [1]
    monkeypatch.setattr(server, "_data_stamp", lambda: tuple(stamp))
    server.set_service(None)
    first = server.get_service()
    assert server.get_service() == first and len(made) == 1  # 그대로면 재사용
    stamp[0] = 2
    assert server.get_service() != first and len(made) == 2  # 파일이 바뀌면 다시 읽기
    server.set_service(None)
