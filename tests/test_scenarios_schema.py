"""시연 시나리오 파일(tests/scenarios/s1~s5.json) 형식 검증 (T10)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from bookexp.models import normalize_request

ROOT = Path(__file__).resolve().parent
SCENARIO_DIR = ROOT / "scenarios"
ORIGINS_PATH = ROOT / "fixtures" / "origins.mock.json"
IDS = ["s1", "s2", "s3", "s4", "s5"]


def _load(sid: str) -> dict:
    return json.loads((SCENARIO_DIR / f"{sid}.json").read_text(encoding="utf-8"))


def _origins() -> dict:
    return json.loads(ORIGINS_PATH.read_text(encoding="utf-8"))["origins"]


@pytest.mark.parametrize("sid", IDS)
def test_scenario_file_opens_and_has_required_keys(sid: str) -> None:
    sc = _load(sid)
    assert sc["id"] == sid
    assert sc["title"]
    assert sc["expected_behavior"] and "\n" not in sc["expected_behavior"]
    assert sc["now"].endswith("+09:00")
    assert isinstance(sc["request"], dict)
    assert isinstance(sc["expect"], dict)


@pytest.mark.parametrize("sid", IDS)
def test_request_passes_normalize_request(sid: str) -> None:
    sc = _load(sid)
    now = datetime.fromisoformat(sc["now"])
    req = normalize_request(sc["request"], now)
    assert 1 <= len(req.books) <= 8


@pytest.mark.parametrize("sid", IDS)
def test_origin_coordinates_match_mock_file(sid: str) -> None:
    origin = _load(sid)["request"]["origin"]
    assert origin["source"] == "preset"
    ref = _origins()[origin["label"]]
    assert origin["lat"] == pytest.approx(ref["lat"])
    assert origin["lng"] == pytest.approx(ref["lng"])


def test_origins_mock_entries_have_source_and_note() -> None:
    for label, item in _origins().items():
        assert item["source_url"].startswith("https://nominatim.openstreetmap.org/"), label
        assert item["_note"] == "목업 전용, 카카오 좌표로 교체 예정", label
