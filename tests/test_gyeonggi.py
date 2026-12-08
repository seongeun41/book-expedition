"""서비스 범위 경기도 전체 (2026-12-08): 표준데이터 선별·자료실 시간 매칭·도서관 이름 찾기·휴관 문장 경고."""
import importlib.util
import json
import pathlib
import sys
from datetime import date
from types import SimpleNamespace

import pytest

from bookexp.closures.resolver import WARN_RULE_UNPARSED, Resolver
from bookexp.models import Library
from bookexp.service import ServiceError, TripService

ROOT = pathlib.Path(__file__).resolve().parents[1]
PROCESSED = ROOT / "data" / "processed"
PANGYO = (37.39542, 127.1103906)  # 판교아지트


def _script(name):
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


std = _script("build_std_gyeonggi")
hours = _script("build_hours")


def csv_row(name, city, address, **kw):
    base = {"도서관명": name, "시도명": "경기도", "시군구명": city, "도서관유형": "공공도서관", "휴관일": "월",
            "평일운영시작시각": "09:00", "평일운영종료시각": "18:00", "토요일운영시작시각": "09:00",
            "토요일운영종료시각": "18:00", "공휴일운영시작시각": "", "공휴일운영종료시각": "", "대출가능권수": "5",
            "대출가능일수": "14", "소재지도로명주소": address, "운영기관명": "", "도서관전화번호": "", "홈페이지주소": "",
            "위도": "37.3", "경도": "127.1", "데이터기준일자": "2026-09-17"}
    return {**base, **kw}


# ── 표준데이터 선별 ─────────────────────────────────────────────────


def test_pick_rows_keeps_public_only_and_one_row_per_library():
    rows = [
        csv_row("상현도서관", "용인시", "경기도 용인시 수지구 법조로 232", **{"공휴일운영시작시각": "07:00",
                                                                     "공휴일운영종료시각": "22:00"}),
        csv_row("상현도서관", "용인시", "경기도 용인시 수지구 법조로 232", **{"공휴일운영시작시각": "09:00",
                                                                     "공휴일운영종료시각": "18:00"}),
        csv_row("중앙도서관(열람실)", "의왕시", "경기도 의왕시 골우물길 49"),
        csv_row("중앙도서관(자료실)", "의왕시", "경기도 의왕시 골우물길 49"),
        csv_row("작은", "용인시", "x", **{"도서관유형": "작은도서관"}),
        csv_row("서울", "종로구", "y", **{"시도명": "서울특별시"}),
    ]
    kept, dropped = std.pick_rows(rows)
    assert [r["도서관명"] for r in kept] == ["상현도서관", "중앙도서관(자료실)"]
    assert kept[0]["공휴일운영시작시각"] == "09:00"  # 운영시간이 짧은 쪽 (헛걸음 방지)
    assert len(dropped) == 2
    built = std.build_rows(rows)
    assert all(r["id"].startswith("gg-") and r["region"].startswith("경기도 ") for r in built)
    assert built == std.build_rows(list(reversed(rows)))  # 원본 순서와 무관
    assert std.build_rows(rows) == built


@pytest.mark.skipif(not (PROCESSED / "std_gyeonggi.json").exists(), reason="std_gyeonggi.json 없음")
def test_seongnam_ids_and_rows_unchanged():
    gy = {r["id"]: r for r in json.loads((PROCESSED / "std_gyeonggi.json").read_text(encoding="utf-8"))}
    sn = [r for r in json.loads((PROCESSED / "std_seongnam.json").read_text(encoding="utf-8"))
          if r["std_type"] == "공공도서관"]
    assert len(sn) == 19
    for r in sn:
        assert gy[r["id"]] == r
    assert all(r["std_type"] == "공공도서관" for r in gy.values())


# ── 경기 API 자료실 시간 매칭 ───────────────────────────────────────


def test_match_gg_same_city_and_city_stem():
    master = {
        "sn-ct": {"id": "sn-ct", "std_name": "중앙도서관", "region": "경기도 성남시", "lat": 37.42, "lng": 127.13},
        "gg-yi": {"id": "gg-yi", "std_name": "용인중앙도서관", "region": "경기도 용인시", "lat": 37.23, "lng": 127.2},
        "gg-ic": {"id": "gg-ic", "std_name": "이천시립어린이도서관", "region": "경기도 이천시", "lat": 37.27,
                  "lng": 127.44},
    }
    gg_rows = [
        {"SIGUN_NM": "용인시", "LIBRRY_NM": "중앙도서관", "REFINE_WGS84_LAT": "37.23", "REFINE_WGS84_LOGT": "127.2"},
        {"SIGUN_NM": "성남시", "LIBRRY_NM": "중앙도서관", "REFINE_WGS84_LAT": "37.42", "REFINE_WGS84_LOGT": "127.13"},
        {"SIGUN_NM": "이천시", "LIBRRY_NM": "이천어린이도서관", "REFINE_WGS84_LAT": "37.27",
         "REFINE_WGS84_LOGT": "127.44"},
        {"SIGUN_NM": "군포시", "LIBRRY_NM": "산본도서관"},
    ]
    got, skipped = hours.match_gg(gg_rows, master)
    assert {k: (v["SIGUN_NM"], v["LIBRRY_NM"]) for k, v in got.items()} == {
        "sn-ct": ("성남시", "중앙도서관"), "gg-yi": ("용인시", "중앙도서관"), "gg-ic": ("이천시", "이천어린이도서관")}
    assert skipped == ["군포시 산본도서관"]
    again, _ = hours.match_gg(list(reversed(gg_rows)), master)
    assert again == got


# ── 도서관 이름 찾기 (시군마다 같은 이름) ──────────────────────────


def _service():
    rows = json.loads((PROCESSED / "library_master.json").read_text(encoding="utf-8"))
    libs = [Library.model_validate(r) for r in rows]
    svc = TripService.__new__(TripService)
    svc.rt = SimpleNamespace(libraries=libs)
    svc.libs = {lb.id: lb for lb in libs}
    return svc


@pytest.mark.skipif(not (PROCESSED / "library_master.json").exists(), reason="마스터 없음")
def test_library_ref_prefers_nearest_same_name():
    svc = _service()
    assert sum(lb.in_scope and lb.std_name == "중앙도서관" for lb in svc.rt.libraries) > 1
    assert svc.library_ref("중앙도서관", PANGYO) == "sn-ct"
    assert svc.library_ref("중앙", PANGYO) == "sn-ct"  # 이름 일부: 출발지 10 km 안만
    assert svc.library_ref("판교도서관") == "sn-pg" and svc.library_ref("판교어린이", PANGYO) == "sn-cpg"
    with pytest.raises(ServiceError) as e:
        svc.library_ref("중앙도서관")  # 출발지를 모르면 후보를 알려 준다
    assert "중앙도서관(성남시)" in str(e.value)


@pytest.mark.skipif(not (PROCESSED / "library_master.json").exists(), reason="마스터 없음")
def test_library_ref_accepts_city_qualified_names():
    """후보 안내 형식 '중앙도서관(성남시)'와 '성남 중앙도서관'을 그대로 다시 넣으면 그 시군의 도서관이 된다."""
    svc = _service()
    for ref in ("중앙도서관(성남시)", "중앙도서관 (성남)", "성남 중앙도서관", "성남시 중앙도서관", "성남시 중앙"):
        assert svc.library_ref(ref) == "sn-ct", ref
    suwon = svc.library_ref("중앙도서관(수원시)")
    assert suwon != "sn-ct" and svc.libs[suwon].region.endswith("수원시")
    with pytest.raises(ServiceError, match="모르는 도서관"):
        svc.library_ref("없는시 중앙도서관")


@pytest.mark.skipif(not (PROCESSED / "library_master.json").exists(), reason="마스터 없음")
def test_display_name_adds_city_only_for_repeated_names(tmp_path):
    """계획·사유에 보이는 이름: 경기도에 같은 이름이 여러 곳이면 '중앙도서관(성남시)', 하나뿐이면 그대로."""
    from bookexp.service import load_runtime
    libs = {lb.id: lb for lb in load_runtime("live", cache_dir=tmp_path).libraries}
    assert libs["sn-ct"].name == "중앙도서관(성남시)"
    assert libs["sn-pg"].name == "판교도서관"
    assert libs["sn-ct"].std_name == "중앙도서관"  # 이름 찾기는 원래 이름으로


# ── 휴관 문장에서 못 읽은 조각 → 경고 ───────────────────────────────


def test_unparsed_rule_piece_warns_not_open_silently():
    lb = Library(id="gg-x", std_name="봉담도서관", std_type="공공도서관", region="경기도 화성시", lat=0, lng=0,
                 regular_rule="매월 첫 번째, 세 번째 월요일, 일요일을 제외한 법정공휴일, 재단창립기념일")
    st = Resolver(coverage=None, warn_regular_only=False).status(lb, date(2026, 12, 16))
    assert st.borrowable
    assert WARN_RULE_UNPARSED.format(parts="재단창립기념일") in st.warnings
    closed = Resolver(coverage=None, warn_regular_only=False).status(lb, date(2026, 12, 7))  # 첫째 월요일
    assert not closed.borrowable
    ok = lb.model_copy(update={"regular_rule": "월+법정공휴일"})
    assert not any("날짜를 알 수 없음" in w for w in Resolver(coverage=None).status(ok, date(2026, 12, 16)).warnings)
