"""T03 도서관 마스터 매칭 (scripts/build_master.py) — 목업 libSrch와 합성 응답 기준."""
import copy
import importlib.util
import json
import math
import pathlib
import subprocess
import sys
from datetime import date, datetime

import pytest

from bookexp.d4l import D4LError, canonical_key, make_client
from bookexp.models import KST, Library
from bookexp.router import EARTH_RADIUS_KM

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_master.py"
STD_PATH = ROOT / "data" / "processed" / "std_seongnam.json"


def _load_script():
    spec = importlib.util.spec_from_file_location("build_master", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_master"] = mod
    spec.loader.exec_module(mod)
    return mod


bm = _load_script()
STD_ROWS = json.loads(STD_PATH.read_text(encoding="utf-8"))
PUBLIC = sorted((r for r in STD_ROWS if r["std_type"] != "작은도서관"), key=lambda r: r["id"])
BY_ID = {r["id"]: r for r in STD_ROWS}
SMALL_ID = "sn-0ba29af5"  # 작은도서관 '한솔'
AS_OF = date(2026, 12, 1)
LIVE_PRIMARY, LIVE_DISTRICTS = bm.QUERIES["live"]
PRIMARY_KEY = canonical_key(LIVE_PRIMARY[0])


# ── 합성 응답 도우미 ────────────────────────────────────────────────


def north(lat: float, meters: float) -> float:
    """위도를 북쪽으로 meters만큼 옮긴다 (haversine과 같은 반지름)."""
    return lat + math.degrees(meters / (EARTH_RADIUS_KM * 1000.0))


def lib_item(code, name, lat, lng, address=""):
    return {"lib": {"libCode": code, "libName": name, "address": address, "latitude": str(lat), "longitude": str(lng)}}


def from_std(lib_id, *, code=None, name=None, shift_m=0.0):
    r = BY_ID[lib_id]
    return lib_item(code or f"C_{lib_id}", name or r["std_name"], north(r["lat"], shift_m), r["lng"], r["address"])


def payload(items, num_found=None):
    return {"response": {"numFound": len(items) if num_found is None else num_found, "libs": items}}


def all_public(**overrides):
    """공공 19곳을 이름·좌표 그대로. overrides[id] = from_std 인자 dict 또는 None(빼기)."""
    out = []
    for r in PUBLIC:
        if r["id"] in overrides:
            if overrides[r["id"]] is None:
                continue
            out.append(from_std(r["id"], **overrides[r["id"]]))
        else:
            out.append(from_std(r["id"]))
    return out


class DictClient:
    """정규 키 → 응답. 부른 순서를 기록한다."""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def get(self, endpoint, params):
        key = canonical_key(params)
        self.calls.append((endpoint, key))
        return copy.deepcopy(self.responses[key])


def run(items, **kw):
    client = DictClient({PRIMARY_KEY: payload(items, **kw)})
    return bm.build(client, STD_ROWS, LIVE_PRIMARY), client


def row(result, lib_id):
    return next(r for r in result.master if r["id"] == lib_id)


def reason(pairs, key):
    return next(why for x, why in pairs if (x["id"] if isinstance(x, dict) else x.code) == key)


# ── 이름 정규화 ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw, want",
    [
        ("판교도서관", "판교도서관"),
        ("성남시립 판교도서관", "판교도서관"),
        ("성남시립판교도서관", "판교도서관"),
        ("시립 중원도서관", "중원도서관"),
        ("성남시 서현도서관", "서현도서관"),
        ("판교어린이도서관(성남시)", "판교어린이도서관"),
        ("중앙 도서관", "중앙도서관"),
        ("（성남）수내도서관", "수내도서관"),
        ("경기성남교육도서관", "경기성남교육도서관"),
        ("경기도교육청성남도서관", "경기성남교육도서관"),
        ("부천시립꿈빛도서관", "꿈빛도서관"),
        ("가평군 설악도서관", "설악도서관"),
        ("안산시 상록수도서관", "상록수도서관"),
        ("오산시 소리울도서관", "소리울도서관"),
    ],
)
def test_norm_name(raw, want):
    assert bm.norm_name(raw) == want


# ── 목업 libSrch ────────────────────────────────────────────────────


def test_mock_libsrch_matches_all_19_public(tmp_path):
    client = make_client("fixture", cache_dir=tmp_path, clock=lambda: datetime(2026, 12, 5, 9, 0, tzinfo=KST))
    result = bm.build(client, STD_ROWS, *bm.QUERIES["fixture"])

    assert len(PUBLIC) == 19
    assert result.missing_public == [] and len(result.matches) == 19
    assert result.d4l_unmatched == []
    assert [r["id"] for r in result.master] == sorted(r["id"] for r in STD_ROWS)
    for r in result.master:
        Library.model_validate(r)
        original = BY_ID[r["id"]]
        assert {k: v for k, v in r.items() if k not in ("d4l_code", "d4l_dtl_region", "in_scope", "notice_coverage")} == {
            k: v for k, v in original.items() if k != "d4l_code"
        }
        if r["std_type"] == "작은도서관":
            assert (r["d4l_code"], r["in_scope"]) == (None, False)
        else:
            assert (r["d4l_code"], r["in_scope"]) == (f"MOCK_{r['id']}", True)
        assert r["notice_coverage"] == (r["site_family"] == "snlib")
    assert sum(r["in_scope"] for r in result.master) == 19
    assert sum(r["in_scope"] and r["notice_coverage"] for r in result.master) == 18  # 교육도서관 제외 (D9)
    assert client.calls_today() == {"libSrch": 1, "total": 1}
    assert client.inner.requests == [("libSrch", "region=MOCK")]


# ── 합성 응답 ───────────────────────────────────────────────────────


def test_slightly_different_names_still_match():
    items = all_public(
        **{
            "sn-pg": {"name": "성남시립 판교도서관", "shift_m": 120},
            "sn-cpg": {"name": "판교어린이도서관(성남시)"},
            "sn-ct": {"name": "중앙 도서관", "shift_m": 290},
            "sn-sh": {"name": "성남시 서현도서관"},
        }
    )
    result, _ = run(items)
    assert result.missing_public == []
    assert result.matches["sn-pg"].code == "C_sn-pg" and round(result.matches["sn-pg"].dist_m) == 120
    assert round(result.matches["sn-ct"].dist_m) == 290
    report = bm.render_report(result, mode="live", as_of=AS_OF)
    assert "| sn-pg | 공공도서관 | 판교도서관 | C_sn-pg | 성남시립 판교도서관 | 120 | true | true |" in report
    assert "공공도서관 매칭 19/19" in report


def test_unique_name_matches_even_if_far():
    """정보나루 좌표는 주소가 같아도 수백 m~10 km 어긋나는 곳이 있어, 같은 이름이 하나뿐이면 거리와 무관하게 맞춘다."""
    items = all_public(**{"sn-pg": {"shift_m": 10776}, "sn-ct": {"shift_m": 250}})
    result, _ = run(items)
    assert result.missing_public == []
    assert result.matches["sn-pg"].code == "C_sn-pg" and round(result.matches["sn-pg"].dist_m) == 10776
    assert row(result, "sn-pg")["in_scope"] is True


def test_duplicate_names_use_300m_rule():
    """같은 이름이 정보나루에 여럿이면 300 m 안의 것만."""
    pg = BY_ID["sn-pg"]
    items = all_public(**{"sn-pg": {"shift_m": 900}}) + [
        lib_item("C_pg_near", pg["std_name"], north(pg["lat"], 120), pg["lng"])]
    result, _ = run(items)
    assert result.matches["sn-pg"].code == "C_pg_near"


def test_alias_name_matches():
    edu = next(r for r in PUBLIC if r["std_name"] == "경기성남교육도서관")
    items = all_public(**{edu["id"]: {"name": "경기도교육청성남도서관", "shift_m": 19971}})
    result, _ = run(items)
    assert result.missing_public == [] and edu["id"] in result.matches


def test_small_library_matched_but_out_of_scope():
    small = BY_ID[SMALL_ID]
    items = all_public() + [lib_item("C_small", small["std_name"], small["lat"], small["lng"])]
    result, _ = run(items)
    r = row(result, SMALL_ID)
    assert r["d4l_code"] == "C_small"
    assert r["in_scope"] is False  # 작은도서관은 코드가 있어도 범위 밖 (D9)
    assert r["notice_coverage"] is True  # site_family == snlib
    assert result.missing_public == []
    assert sum(x["in_scope"] for x in result.master) == 19


def test_name_mismatch_reported_with_nearby_candidate():
    items = all_public(**{"sn-ct": {"name": "성남중앙공공도서관", "code": "C_X"}})
    result, _ = run(items)
    assert result.missing_public == ["sn-ct"]
    assert reason(result.std_unmatched, "sn-ct") == "이름 불일치: 300 m 안 정보나루 '성남중앙공공도서관'(C_X, 0 m)"
    assert reason(result.d4l_unmatched, "C_X") == "이름 불일치: 300 m 안 표준데이터 '중앙도서관'(sn-ct, 0 m)"


def test_missing_from_d4l_and_missing_coords():
    items = all_public(**{"sn-wr": None})
    bj = BY_ID["sn-bj"]
    items = [i for i in items if i["lib"]["libCode"] != "C_sn-bj"] + [lib_item("C_sn-bj", bj["std_name"], "", "")]
    result, _ = run(items)
    assert result.missing_public == ["sn-wr"]
    assert reason(result.std_unmatched, "sn-wr") == "정보나루 목록에 같은 이름도, 300 m 안 도서관도 없음"
    assert result.matches["sn-bj"].code == "C_sn-bj"  # 좌표가 없어도 이름이 하나뿐이면 맞춘다


def test_pangyo_daejang_reported_as_excluded():
    pg = BY_ID["sn-pg"]
    items = all_public() + [lib_item("C_DJ", "성남시립판교대장도서관", north(pg["lat"], 3000), pg["lng"])]
    result, _ = run(items)
    assert reason(result.d4l_unmatched, "C_DJ") == "표준데이터에 없어 v1 제외 (D9)"
    report = bm.render_report(result, mode="live", as_of=AS_OF)
    assert "| C_DJ | 성남시립판교대장도서관 | - | 표준데이터에 없어 v1 제외 (D9) |" in report
    assert "libSrch 결과에 없음" not in report

    plain, _ = run(all_public())
    assert "- 판교대장도서관: libSrch 결과에 없음 (표준데이터에도 없어 v1 제외, D9)." in bm.render_report(
        plain, mode="live", as_of=AS_OF
    )


def test_one_to_one_nearest_wins():
    items = all_public(**{"sn-pg": {"code": "C_A", "shift_m": 200}}) + [
        from_std("sn-pg", code="C_B", name="성남시립판교도서관", shift_m=20)
    ]
    result, _ = run(items)
    assert result.matches["sn-pg"].code == "C_B"
    assert [lb.code for lb, _ in result.d4l_unmatched] == ["C_A"]
    assert reason(result.d4l_unmatched, "C_A") == "이름·거리(200 m)는 맞으나 표준데이터 sn-pg에 더 가까운 C_B가 배정됨"


def test_error_response_raises():
    client = DictClient({PRIMARY_KEY: {"response": {"error": "API 활성화 상태가아닙니다."}}})
    with pytest.raises(D4LError):
        bm.build(client, STD_ROWS, LIVE_PRIMARY, LIVE_DISTRICTS)


def test_truncated_page_is_warned():
    result, client = run(all_public(), num_found=120)
    assert result.warnings == [
        f"libSrch `{PRIMARY_KEY}`: numFound 120 > 받은 19곳 — 일부 누락 가능 (pageSize {bm.PAGE_SIZE})"
    ]
    assert "## 경고" in bm.render_report(result, mode="live", as_of=AS_OF)
    assert client.calls == [("libSrch", PRIMARY_KEY)]
    assert dict(p.split("=", 1) for p in PRIMARY_KEY.split("&")) == {"region": "31"}  # 경기도 전체


# ── live 세부 지역 코드 ─────────────────────────────────────────────


def _district_responses(items_by_code, primary=None):
    """세부 지역 코드 → 도서관들. 나머지 코드는 빈 응답."""
    out = {PRIMARY_KEY: payload(primary if primary is not None else [i for v in items_by_code.values() for i in v])}
    for q in LIVE_DISTRICTS:
        out[canonical_key(q)] = payload(items_by_code.get(q["dtl_region"], []))
    return out


def test_live_queries_are_region_then_every_district():
    from bookexp.holdings import DISTRICTS

    assert LIVE_PRIMARY == [{"region": "31"}]
    assert [q["dtl_region"] for q in LIVE_DISTRICTS] == list(DISTRICTS)
    assert len(DISTRICTS) == 41 and "31020" not in DISTRICTS  # 성남시 코드는 0건, 구 코드로 등록


def test_districts_record_code_and_address_mismatch():
    by_gu = {"31021": [], "31022": [], "31023": []}
    for r in PUBLIC:
        gu = next((c for c, n in (("31021", "수정구"), ("31022", "중원구"), ("31023", "분당구")) if n in r["address"]))
        by_gu[gu].append(from_std(r["id"]))
    # 주소는 수정구인데 분당구 코드로 등록된 도서관 (실제: 고등도서관)
    moved = by_gu["31021"].pop()
    by_gu["31023"].append(moved)
    client = DictClient(_district_responses(by_gu))
    result = bm.build(client, STD_ROWS, LIVE_PRIMARY, LIVE_DISTRICTS)
    assert result.missing_public == []
    assert len(client.calls) == 1 + len(LIVE_DISTRICTS)
    moved_id = moved["lib"]["libCode"].removeprefix("C_")
    assert row(result, moved_id)["d4l_dtl_region"] == "31023"
    assert all(row(result, r["id"])["d4l_dtl_region"] in by_gu for r in PUBLIC)
    check = next(d for d in result.districts if d.code == "31023")
    assert len(check.codes) == len(by_gu["31023"]) and len(check.mismatched) == 1
    report = bm.render_report(result, mode="live", as_of=AS_OF)
    assert "## 세부 지역 코드 확인" in report and "코드별 합집합 19곳 / 시도 전체(region만) 19곳" in report
    assert "`region=31` + 세부 지역 코드 41건" in report


def test_district_only_library_is_merged():
    """시도 전체 조회에 빠진 도서관도 세부 지역 조회에 나오면 합친다."""
    wr = from_std("sn-wr")
    primary = [i for i in all_public() if i["lib"]["libCode"] != "C_sn-wr"]
    client = DictClient(_district_responses({"31021": [wr]}, primary=primary))
    result = bm.build(client, STD_ROWS, LIVE_PRIMARY, LIVE_DISTRICTS)
    assert result.missing_public == [] and row(result, "sn-wr")["d4l_dtl_region"] == "31021"
    assert "C_sn-wr" not in result.region_codes


def test_same_name_in_other_city_does_not_match():
    """경기도에는 '중앙도서관'이 시군마다 있다: 다른 시군의 같은 이름은 후보가 아니다."""
    ct = BY_ID["sn-ct"]
    other = lib_item("C_YI", "중앙도서관", ct["lat"], ct["lng"], "경기도 용인시 처인구 중부대로 1199")
    result, _ = run(all_public(**{"sn-ct": None}) + [other])
    assert result.missing_public == ["sn-ct"]
    assert reason(result.std_unmatched, "sn-ct") == "이름 불일치: 300 m 안 정보나루 '중앙도서관'(C_YI, 0 m)"


# ── 결정성 ──────────────────────────────────────────────────────────


def test_same_input_same_output_regardless_of_order():
    items = all_public(**{"sn-pg": {"shift_m": 400}, "sn-ct": {"name": "중앙 도서관"}})
    a, _ = run(items)
    b, _ = run(list(reversed(items)))
    assert bm.render_master(a) == bm.render_master(b)
    assert bm.render_report(a, mode="live", as_of=AS_OF) == bm.render_report(b, mode="live", as_of=AS_OF)


# ── 명령줄 ──────────────────────────────────────────────────────────


def _cli(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True, encoding="utf-8", cwd=ROOT
    )


# ── 실제 마스터 (data/processed, 2026-12-08 경기도 전체) ────────────


def test_repo_master_is_gyeonggi_and_keeps_seongnam():
    from bookexp.holdings import DISTRICTS, district_code

    master = json.loads((ROOT / "data" / "processed" / "library_master.json").read_text(encoding="utf-8"))
    scoped = [r for r in master if r["in_scope"]]
    assert all(r["region"].startswith("경기도 ") and r["std_type"] == "공공도서관" for r in master)
    assert len(scoped) > 250 and len({r["region"] for r in scoped}) >= 30
    assert all(r["d4l_dtl_region"] in DISTRICTS for r in scoped)
    sn = sorted(r["id"] for r in scoped if r["region"] == "경기도 성남시")
    assert len(sn) == 19 and {"sn-pg", "sn-sh", "sn-ct", "sn-cpg"} <= set(sn)
    # 주소로 고른 코드와 등록 코드가 다른 곳은 몇 곳뿐 (holdings는 등록 코드를 먼저 쓴다)
    assert sum(district_code(r["address"]) != r["d4l_dtl_region"] for r in scoped) <= 10
    assert len({r["id"] for r in master}) == len(master)


def test_cli_fixture_run_writes_only_to_out(tmp_path):
    repo_master = ROOT / "data" / "processed" / "library_master.json"
    before = repo_master.stat().st_mtime_ns if repo_master.exists() else None
    out = tmp_path / "out"
    proc = _cli("--mode", "fixture", "--out", out)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    master = json.loads((out / "library_master.json").read_text(encoding="utf-8"))
    assert len(master) == len(STD_ROWS) and sum(r["in_scope"] for r in master) == 19
    report = (out / "match_report.md").read_text(encoding="utf-8")
    assert "공공도서관 매칭 19/19" in report and "목업" in report
    after = repo_master.stat().st_mtime_ns if repo_master.exists() else None
    assert before == after  # 저장소 마스터를 건드리지 않음


def test_cli_fixture_root_incomplete_exits_3(tmp_path):
    root = tmp_path / "fx"
    root.mkdir()
    items = [from_std(r["id"], code=f"MOCK_{r['id']}", name="다른이름도서관" if r["id"] == "sn-pg" else None)
             for r in PUBLIC]
    (root / "libSrch.json").write_text(
        json.dumps({"_mock": True, "entries": {"region=MOCK": payload(items)}}, ensure_ascii=False), encoding="utf-8"
    )
    out = tmp_path / "out"
    proc = _cli("--mode", "fixture", "--out", out, "--fixture-root", root)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "sn-pg" in proc.stdout
    report = (out / "match_report.md").read_text(encoding="utf-8")
    assert "공공도서관 매칭 18/19" in report


def test_cli_rejects_fixture_root_in_live(tmp_path):
    proc = _cli("--mode", "live", "--out", tmp_path, "--fixture-root", tmp_path)
    assert proc.returncode == 2
    assert not (tmp_path / "library_master.json").exists()
