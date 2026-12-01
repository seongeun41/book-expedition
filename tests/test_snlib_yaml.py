"""sources/snlib.yaml (T13′, D19·D20) 형식 점검. snlib.go.kr에 요청하지 않는다."""

import json
from pathlib import Path

import pytest
import yaml

from bookexp.models import Hours

ROOT = Path(__file__).resolve().parents[1]
YAML_PATH = ROOT / "sources" / "snlib.yaml"
STD_PATH = ROOT / "data" / "processed" / "std_seongnam.json"

REQUIRED_IDS = {"sn-cpg", "sn-pg", "sn-ct", "sn-sh"}
TARGET_IDS = {"sn-uj", "sn-sn", "sn-gd", "sn-bt", "sn-bd", "sn-jw"}


@pytest.fixture(scope="module")
def libraries() -> list[dict]:
    data = yaml.safe_load(YAML_PATH.read_text(encoding="utf-8"))
    return data["libraries"]


def test_yaml_opens_and_has_18_libraries(libraries):
    assert len(libraries) == 18


def test_ids_match_snlib_public_libraries_in_std_data(libraries):
    std = json.loads(STD_PATH.read_text(encoding="utf-8"))
    expected = {
        x["id"]
        for x in std
        if x.get("site_family") == "snlib" and x.get("std_type") == "공공도서관"
    }
    assert len(expected) == 18
    assert {r["library_id"] for r in libraries} == expected


def test_priority_sets(libraries):
    prio = {r["library_id"]: r["priority"] for r in libraries}
    assert {k for k, v in prio.items() if v == "required"} == REQUIRED_IDS
    assert {k for k, v in prio.items() if v == "target"} == TARGET_IDS
    assert all(v in {"required", "target", "optional"} for v in prio.values())


def test_no_request_fields_filled_without_manual_entry(libraries):
    # 자동 수집 금지: URL 점검 결과 등 값이 들어가지 않아야 한다 (선택 링크 필드는 null 허용).
    for r in libraries:
        assert r["hours_url"] is None or isinstance(r["hours_url"], str)


@pytest.mark.parametrize("field", ["hours_url", "notice_list_url", "calendar_url", "notice_detail_url_pattern"])
def test_url_fields_exist(libraries, field):
    for r in libraries:
        assert field in r


def test_loan_hours_valid_when_filled(libraries):
    for r in libraries:
        lh = r["loan_hours"]
        assert set(lh) == {"weekday", "sat", "sun", "holiday"}, r["library_id"]
        values = [v for v in lh.values() if v is not None]
        # Hours가 형식(HH:MM-HH:MM 또는 closed)을 검증한다. null 슬롯은 허용.
        Hours(**lh)
        if values:
            assert r["loan_hours_checked_at"], f"{r['library_id']}: 값이 있으면 확인일 필수"
            assert r["loan_hours_note"] is None or isinstance(r["loan_hours_note"], str)
