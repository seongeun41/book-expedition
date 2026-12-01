"""시나리오 실행기: tests/scenarios/*.json을 MCP 서버 도구로 돌리고 기대 행동을 확인한다 (T17·T20).

사용: .venv/Scripts/python scripts/run_scenario.py [s1 s2 ...] [--mode fixture|live] [--repeat N] [--show]
- 시나리오의 `now`를 시계로 쓰므로 언제 돌려도 같은 결과가 나와야 한다.
- --repeat N: 같은 시나리오를 N번 돌려 결과(JSON)가 모두 같은지 비교한다.
- --scenarios-dir: 시나리오 폴더 (기본 tests/scenarios = 목업용). 실제 데이터용은 tests/scenarios/live.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import sys
import tempfile
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8")

from mcp import Client  # noqa: E402

from bookexp import server  # noqa: E402
from bookexp.service import TripService, load_runtime  # noqa: E402

SCENARIOS = ROOT / "tests" / "scenarios"


def check(sc: dict, result: dict) -> list[str]:
    """시나리오 `expect`와 결과를 비교해 어긋난 점 목록을 돌려준다."""
    ps, works = result["planset"], result["works"]
    title = {wid: w["display"]["title"] for wid, w in works.items()}
    exp, problems = sc.get("expect", {}), []
    if "min_plans" in exp and len(ps["plans"]) < exp["min_plans"]:
        problems.append(f"안 {len(ps['plans'])}개 < {exp['min_plans']}")
    excluded = {e["library_id"] for e in ps["excluded"]}
    for lid in exp.get("excluded_include", []):
        if lid not in excluded:
            problems.append(f"{lid}가 excluded에 없음")
    closed_only = {title.get(m["work_id"]) for m in ps["missing"] if m["cause"] == "closed_only"}
    for t in exp.get("closed_only_titles", []):
        if t not in closed_only:
            problems.append(f"'{t}'가 closed_only가 아님")
    queries = {d["query"] for d in (ps.get("disambiguation") or [])}
    for q in exp.get("disambiguation_queries", []):
        if q not in queries:
            problems.append(f"'{q}' 동명이서 선택지 없음")
    if "all_plans_visit" in exp:
        lid = exp["all_plans_visit"]
        if not ps["plans"] or any(lid not in [v["library_id"] for v in p["visits"]] for p in ps["plans"]):
            problems.append(f"모든 안이 {lid}를 들르지 않음")
    if exp.get("radius_suggestion") and not ps.get("radius_suggestion"):
        problems.append("반경 확장 제안 없음")
    return problems


async def run_one(sc: dict) -> dict:
    req = dict(sc["request"])
    args = {k: req[k] for k in ("books", "origin", "date") if k in req}
    for k in ("depart_at", "finish_by", "radius_km", "max_libraries", "max_travel_min", "transport", "cards"):
        if k in req:
            args[k] = req[k]
    cons = req.get("constraints", [])
    if cons:
        args["must_visit"] = [c["library_id"] for c in cons if c["type"] == "must_visit"]
        args["exclude"] = [c["library_id"] for c in cons if c["type"] == "exclude"]
    async with Client(server.mcp, raise_exceptions=True) as client:
        res = await client.call_tool("plan_library_trip", args)
    if res.is_error:
        raise RuntimeError(res.content[0].text if res.content else "도구 오류")
    return res.structured_content if res.structured_content else json.loads(res.content[0].text)


def summarize(result: dict) -> str:
    ps = result["planset"]
    plans = ", ".join(f"{p['plan_id']} {p['books_got']}권 {'→'.join(v['library_id'] for v in p['visits'])} "
                      f"[{p['signature']}]" for p in ps["plans"]) or "안 없음"
    excluded = ", ".join(e["library_id"] for e in ps["excluded"]) or "-"
    missing = ", ".join(sorted({m["cause"] for m in ps["missing"]})) or "-"
    return f"{plans} · 제외 {excluded} · 못 빌림 {missing}"


def closure_label(args) -> str:
    if args.real_closures:
        return "홈페이지 대장(data/processed/closures) + 공공데이터"
    if args.mode == "fixture":
        return "목업 공지 + 정기 규칙"
    return "공공데이터만 (표준데이터 정기 휴관 + 경기데이터드림 자료실 시간·휴관일, D26)"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--mode", default="fixture")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--real-closures", action="store_true",
                    help="홈페이지 휴관 대장 data/processed/closures/*.json을 더한다 — 도서관 승낙 뒤 비교용 (D26). "
                         "기본: fixture는 목업 공지, live는 공공데이터만")
    ap.add_argument("--persist-cache", action="store_true",
                    help="임시 폴더 대신 실제 하루 캐시(data/processed/cache)를 쓴다 — 촬영 전 캐시 채우기용")
    ap.add_argument("--report", type=pathlib.Path, help="일관성 보고서(markdown)를 이 경로에 쓴다 (T20)")
    ap.add_argument("--scenarios-dir", type=pathlib.Path, default=SCENARIOS,
                    help="시나리오 폴더 (기본 tests/scenarios = 목업용, 실제 데이터용은 tests/scenarios/live)")
    args = ap.parse_args()
    scenarios_dir = args.scenarios_dir if args.scenarios_dir.is_absolute() else ROOT / args.scenarios_dir
    files = sorted(scenarios_dir.glob("s*.json"))
    if not files:
        print(f"시나리오 없음: {scenarios_dir}")
        return 2
    if args.ids:
        files = [f for f in files if f.stem in args.ids]
    failed = 0
    rows: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        for f in files:
            sc = json.loads(f.read_text(encoding="utf-8"))
            now = datetime.fromisoformat(sc["now"])
            # 목업은 시나리오 시각으로 고정, 실제 모드는 오늘 날짜로 캐시·기준일을 잡는다
            clock = (lambda: now) if args.mode == "fixture" else None
            # 실제 모드는 항상 실제 하루 캐시 (임시 캐시면 같은 요청이 다시 나가 하루 한도 500건을 태운다)
            cache = None if (args.persist_cache or args.mode != "fixture") else pathlib.Path(tmp) / "cache"
            outputs = []
            for _ in range(args.repeat):
                closures = ROOT / "data" / "processed" / "closures" if args.real_closures else None
                server.set_service(TripService(load_runtime(args.mode, clock=clock, closures_dir=closures,
                                                            cache_dir=cache)))
                outputs.append(asyncio.run(run_one(sc)))
            result = outputs[0]
            problems = check(sc, result)
            dumps = [json.dumps(o, sort_keys=True, ensure_ascii=False) for o in outputs]
            same = all(d == dumps[0] for d in dumps)
            if not same:
                problems.append(f"{args.repeat}회 반복 결과가 다름")
            status = "통과" if not problems else "실패: " + "; ".join(problems)
            print(f"[{sc['id']}] {sc['title']} — {status}")
            print(f"    기대 행동: {sc['expected_behavior']}")
            if args.show:
                print("\n" + result["text"] + "\n")
            failed += bool(problems)
            rows.append(f"| {sc['id']} | {sc['title']} | {'통과' if not problems else '실패'} | "
                        f"{args.repeat}회 {'동일' if same else '불일치'} | {summarize(result)} | "
                        f"{'; '.join(problems) or '-'} |")
    server.set_service(None)
    if args.report:
        lines = [
            "# 일관성 반복 테스트 (T20)", "",
            f"- 모드: 소장 `{args.mode}`, 휴관 {closure_label(args)}",
            f"- 시나리오: `{scenarios_dir.relative_to(ROOT).as_posix() if scenarios_dir.is_relative_to(ROOT) else scenarios_dir}`",
            f"- 반복: 시나리오마다 {args.repeat}회, 결과 JSON 전체를 비교", "",
            f"결과: {len(files) - failed}/{len(files)} 통과, 불일치 {sum('불일치' in r for r in rows)}건", "",
            "| id | 시나리오 | 기대 행동 확인 | 반복 | 결과 요약 (안 권수 방문순서 [서명]) | 문제 |",
            "|---|---|---|---|---|---|", *rows,
        ]
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        print(f"→ {args.report}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
