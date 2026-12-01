"""T14′ 운영자 확인 휴관 대장 검증·변환 테스트 (decisions.md D20)."""
import copy
import json
import pathlib
import subprocess
import sys
from datetime import date

import pytest
import yaml

from bookexp.closures.ledger import LedgerError, build
from bookexp.closures.resolver import Resolver, load_closures
from bookexp.models import Library

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_closures.py"
TEMPLATE = ROOT / "data" / "manual" / "closures" / "2026-12.yaml"

LIBS = [Library.model_validate(r) for r in json.loads((ROOT / "data/processed/std_seongnam.json").read_text(
    encoding="utf-8")) if r["std_type"] == "공공도서관" and r["site_family"] == "snlib"]
URL = "https://www.snlib.go.kr/pg/20001/bbsPostDetail.do?postIdx=1"  # 테스트용 형식 예시 (실제 공지 번호 아님)

# HANDOFF 2.2의 판교 12월 요지를 대장 형식으로 옮긴 테스트 입력
PANGYO = {
    "status": "confirmed",
    "notice_title": "판교도서관 2026년 12월 휴관안내",
    "notice_url": URL,
    "posted_at": "2026-11-24",
    "checked_at": "2026-12-05",
    "rechecked_at": None,
    "calendar_checked": False,
    "weekly_rooms_closed": ["금"],
    "closed_all": [{"day": 11, "wd": "금"}, {"day": 25, "wd": "금", "note": "성탄절"}],
    "closed_rooms": [{"day": 4, "wd": "금", "note": "일반열람실 개방"}, {"day": 18, "wd": "금"}],
}


def ledger(**libs):
    return {"month": "2026-12", "libraries": copy.deepcopy(libs)}


def errors_of(led, **kw):
    with pytest.raises(LedgerError) as e:
        build(led, LIBS, **kw)
    return e.value.errors


def test_blank_ledger_is_valid():
    led = ledger(**{k: {"status": "unchecked"} for k in ("sn-cpg", "sn-pg", "sn-ct", "sn-sh")})
    res = build(led, LIBS)
    assert res.coverage == [] and res.events == []
    assert any("필수 도서관" in w for w in res.warnings)


def test_committed_ledger_is_valid():
    """저장소의 대장(수집기가 채움, D22)이 검증을 통과하고 필수 4곳을 포함한다."""
    led = yaml.safe_load(TEMPLATE.read_text(encoding="utf-8"))
    res = build(led, LIBS)
    covered = {c["library_id"] for c in res.coverage}
    assert {"sn-cpg", "sn-pg", "sn-ct", "sn-sh"} <= covered


def test_pangyo_december():
    """완료 기준 (a): 12/4·12/18 rooms, 12/11·12/25 all."""
    res = build(ledger(**{"sn-pg": PANGYO}), LIBS)
    got = {(e["date"], e["scope"], e["type"]) for e in res.events}
    assert got == {("2026-12-04", "rooms", "temporary"), ("2026-12-11", "all", "regular"),
                   ("2026-12-18", "rooms", "temporary"), ("2026-12-25", "all", "holiday")}
    assert all(e["source_url"] == URL and e["posted_at"] == "2026-11-24" for e in res.events)
    assert res.coverage == [{"library_id": "sn-pg", "month": "2026-12", "notice_url": URL,
                             "posted_at": "2026-11-24", "checked_at": "2026-12-05", "rechecked_at": None}]
    assert "합계 2일" in res.review_md  # 규칙상 열림인데 닫힌 날: 4일, 18일


def test_output_feeds_resolver(tmp_path):
    res = build(ledger(**{"sn-pg": PANGYO}), LIBS)
    p = tmp_path / "2026-12.json"
    p.write_text(res.to_json(), encoding="utf-8")
    events, coverage = load_closures([p])
    st = Resolver(events, coverage).status(next(lb for lb in LIBS if lb.id == "sn-pg"), date(2026, 12, 18))
    assert not st.borrowable and st.source_urls == [URL]


def test_wrong_weekday_fails():
    """V2: 요일 오타."""
    bad = copy.deepcopy(PANGYO)
    bad["closed_rooms"][1]["wd"] = "목"
    errs = errors_of(ledger(**{"sn-pg": bad}))
    assert any("12/18는 금요일인데" in e for e in errs)


def test_day_outside_month_fails():
    bad = copy.deepcopy(PANGYO)
    bad["closed_rooms"].append({"day": 32, "wd": "금"})
    assert any("없는 날" in e for e in errors_of(ledger(**{"sn-pg": bad})))


def test_same_day_all_and_rooms_fails():
    """V3."""
    bad = copy.deepcopy(PANGYO)
    bad["closed_rooms"].append({"day": 11, "wd": "금"})
    assert any("closed_all과 closed_rooms" in e for e in errors_of(ledger(**{"sn-pg": bad})))


def test_regular_rule_missing_fails():
    """V4: 표준데이터 규칙상 휴관(둘째 금 12/11)이 대장에 없음."""
    bad = copy.deepcopy(PANGYO)
    bad["closed_all"] = [{"day": 25, "wd": "금"}]
    bad["closed_rooms"].append({"day": 11, "wd": "금"})
    errs = errors_of(ledger(**{"sn-pg": bad}))
    assert any("12/11(금)은 표준데이터 규칙상 휴관" in e for e in errs)


def test_rule_exception_allows_difference():
    ok = copy.deepcopy(PANGYO)
    ok["closed_all"] = [{"day": 25, "wd": "금"}]
    ok["closed_rooms"].append({"day": 11, "wd": "금"})
    ok["rule_exceptions"] = [{"day": 11, "wd": "금", "note": "공지상 자료실만 휴실"}]
    res = build(ledger(**{"sn-pg": ok}), LIBS)
    assert "공지상 자료실만 휴실" in res.review_md


def test_weekly_rooms_sentence_checked():
    """V5: '매주 금요일 자료실 휴실'인데 12/18이 빠짐."""
    bad = copy.deepcopy(PANGYO)
    bad["closed_rooms"] = [{"day": 4, "wd": "금"}]
    assert any("빠진 날: 18일" in e for e in errors_of(ledger(**{"sn-pg": bad})))


def test_confirmed_needs_evidence_and_path():
    """V6."""
    bad = copy.deepcopy(PANGYO)
    bad["notice_url"] = "https://www.snlib.go.kr/sh/20001/bbsPostDetail.do?postIdx=1"
    assert any("로 시작해야" in e for e in errors_of(ledger(**{"sn-pg": bad})))
    bad = copy.deepcopy(PANGYO)
    bad["posted_at"] = None
    assert any("모두 필요" in e for e in errors_of(ledger(**{"sn-pg": bad})))
    bad = copy.deepcopy(PANGYO)
    bad["posted_at"] = "2026-12-06"
    assert any("보다 늦습니다" in e for e in errors_of(ledger(**{"sn-pg": bad})))


def test_unknown_library_and_key_fail():
    """V1."""
    errs = errors_of(ledger(**{"sn-xx": PANGYO}))
    assert any("대상 도서관이 아닙니다" in e for e in errs)
    bad = copy.deepcopy(PANGYO)
    bad["memo"] = "x"
    assert any("알 수 없는 키: memo" in e for e in errors_of(ledger(**{"sn-pg": bad})))


def test_unchecked_with_dates_fails():
    bad = copy.deepcopy(PANGYO)
    bad["status"] = "unchecked"
    assert any("status가 unchecked인데" in e for e in errors_of(ledger(**{"sn-pg": bad})))


def test_strict_requires_required_four_rechecked():
    """V7."""
    errs = errors_of(ledger(**{"sn-pg": PANGYO}), strict=True)
    assert any("[sn-pg] 제출용" in e for e in errs)
    assert {"[sn-cpg] 필수 도서관이 대장에 없습니다", "[sn-ct] 필수 도서관이 대장에 없습니다",
            "[sn-sh] 필수 도서관이 대장에 없습니다"} <= set(errs)
    # strict가 아니면 경고만
    assert any("[sn-cpg] 필수 도서관이 대장에 없습니다" in w for w in build(ledger(**{"sn-pg": PANGYO}), LIBS).warnings)
    led = ledger(**{"sn-pg": {**PANGYO, "rechecked_at": "2026-12-10", "calendar_checked": True}},
                 **{k: {"status": "unchecked"} for k in ("sn-cpg", "sn-ct", "sn-sh")})
    errs = errors_of(led, strict=True)
    assert {e.split("]")[0] + "]" for e in errs} == {"[sn-cpg]", "[sn-ct]", "[sn-sh]"}


def test_uncertain_and_extra_and_short_hours():
    ok = copy.deepcopy(PANGYO)
    ok["uncertain"] = [{"day": 2, "wd": "수", "scope": "rooms", "note": "점검 가능성"}]
    ok["extra"] = [{"day": 9, "wd": "수", "scope": "all", "note": "임시휴관",
                    "url": "https://www.snlib.go.kr/pg/20001/bbsPostDetail.do?postIdx=2", "posted_at": "2026-12-03"}]
    ok["short_hours"] = [{"day": 16, "wd": "수", "hours": "09:00-13:00", "note": "단축 운영"}]
    res = build(ledger(**{"sn-pg": ok}), LIBS)
    by_day = {e["date"]: e for e in res.events}
    assert by_day["2026-12-02"]["confidence"] == 0.5
    assert by_day["2026-12-09"]["source_url"].endswith("postIdx=2") and by_day["2026-12-09"]["posted_at"] == "2026-12-03"
    assert by_day["2026-12-16"]["type"] == "short_hours" and by_day["2026-12-16"]["hours"] == "09:00-13:00"


def test_script_writes_byte_identical_output(tmp_path):
    """완료 기준 (c): 두 번 실행한 출력이 바이트 단위로 같다. 실패하면 아무것도 쓰지 않는다."""
    src = tmp_path / "2026-12.yaml"
    src.write_text(yaml.safe_dump(ledger(**{"sn-pg": PANGYO}), allow_unicode=True), encoding="utf-8")
    outs = []
    for i in range(2):
        out = tmp_path / f"out{i}"
        r = subprocess.run([sys.executable, str(SCRIPT), "--input", str(src), "--out-dir", str(out)],
                           capture_output=True, text=True, encoding="utf-8")
        assert r.returncode == 0, r.stdout + r.stderr
        outs.append(((out / "2026-12.json").read_bytes(), (out / "2026-12_review.md").read_bytes()))
    assert outs[0] == outs[1]

    bad = copy.deepcopy(PANGYO)
    bad["closed_rooms"][1]["wd"] = "목"
    src.write_text(yaml.safe_dump(ledger(**{"sn-pg": bad}), allow_unicode=True), encoding="utf-8")
    out = tmp_path / "bad"
    r = subprocess.run([sys.executable, str(SCRIPT), "--input", str(src), "--out-dir", str(out)],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 1 and "검증 실패" in r.stdout and not out.exists()


def test_service_adds_ledger_note(tmp_path):
    """T16 보완: 대장 JSON을 읽으면 결과에 확인일 문구 한 줄, s2에서 판교는 대장 URL을 근거로 제외."""
    from datetime import datetime

    from bookexp.models import KST
    from bookexp.service import TripService, load_runtime

    closures = tmp_path / "closures"
    closures.mkdir()
    res = build(ledger(**{"sn-pg": {**PANGYO, "rechecked_at": "2026-12-10"}}), LIBS)
    (closures / "2026-12.json").write_text(res.to_json(), encoding="utf-8")
    (closures / "2026-12_review.md").write_text(res.review_md, encoding="utf-8")  # 같은 폴더에 있어도 무시
    now = datetime(2026, 12, 17, 8, tzinfo=KST)
    svc = TripService(load_runtime("fixture", clock=lambda: now, cache_dir=tmp_path / "cache", closures_dir=closures))
    out = svc.plan({"books": ["구름빵", "어린 왕자"], "origin": "판교아지트", "date": "2026-12-18", "depart_at": "10:00"})
    note = "휴관·휴실 정보: 성남시도서관 홈페이지 달력·휴관 공지 기준 (확인일 2026-12-10). 방문 전 도서관 공지를 확인하세요."
    assert note in out.planset.warnings and note in out.text
    pg = next(e for e in out.planset.excluded if e.library_id == "sn-pg")
    assert pg.source_url == URL
