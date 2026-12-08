"""경기데이터드림 공공도서관 현황 API 해석·합치기 테스트 (D23). 네트워크 없음."""
import json
import sys
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from bookexp import gg
from bookexp.gg import GGError, fetch_libraries, library_hours, parse_recsroom_hours, parse_rest
from bookexp.models import KST

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_hours import d4l_operating, merge, merge_slot, parse_d4l_operating  # noqa: E402

# 2026-12-01 응답의 자료실 시간 문장 형식 (도서관 이름 → (문장, 12월 평일, 12월 주말))
CASES = {
    "서현": ("평일(종합자료실 09:00-22:00 / 어린이열람실,기타자료실 09:00-18:00), 주말(종합자료실,어린이열람실,기타자료실 09:00-18:00)",
           "09:00-22:00", "09:00-18:00"),
    "구미": ("문헌실 평일 09:00~22:00, 주말 09:00~18:00 기타자료실 09:00~18:00(주말동일)", "09:00-22:00", "09:00-18:00"),
    "논골": ("평일 09:00~20:00 주말: 09:00~18:00", "09:00-20:00", "09:00-18:00"),
    "무지개": ("평일  하절기 09:00-20:00, 동절기 09:00-18:00 토일 09:00~18:00", "09:00-18:00", "09:00-18:00"),
    "수정": ("평일 09:00-22:00(문헌정보실,전자정보실), 09:00-18:00(어린이가족열람실) / 주말 09:00-18:00(문헌정보실,어린이가족열람실,전자정보실)",
           "09:00-22:00", "09:00-18:00"),
    "중앙": ("자료실 평일 09:00~22:00(문헌정보실),  자료실 평일 09:00~18:00(어린이가족열람실,전자정보실),  자료실 주말 09:00~18:00",
           "09:00-22:00", "09:00-18:00"),
    "중원어린이": ("평일 09:00~20:00 주말: 09:00~18:00 (동절기(11~2월)는 평일,주말 9:00~18:00)", "09:00-18:00", "09:00-18:00"),
    "책테마파크": ("09:00~18:00", "09:00-18:00", "09:00-18:00"),
    "판교어린이": ("자료실 평일 09:00 ~ 20:00(3~10월), 09:00~18:00(11~2월), 자료실 주말 09:00~18:00(연중)",
              "09:00-18:00", "09:00-18:00"),
    "교육": ("평일 09:00~22:00(자료공간, 청소년공간, 정보공간), 09:00~18:00(어린이공간)  주말 09:00~17:00(자료공간, 어린이공간)",
           "09:00-22:00", "09:00-17:00"),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_recsroom_hours_december(name):
    text, wk, we = CASES[name]
    assert parse_recsroom_hours(text, 12) == (wk, we)


def test_recsroom_hours_summer_columns():
    assert parse_recsroom_hours(CASES["무지개"][0], 6)[0] == "09:00-20:00"
    assert parse_recsroom_hours(CASES["판교어린이"][0], 6)[0] == "09:00-20:00"
    assert parse_recsroom_hours(CASES["중원어린이"][0], 6) == ("09:00-20:00", "09:00-18:00")


@pytest.mark.parametrize("text, weekly, holiday", [
    ("매주 금요일 및 법정공휴일", ["금"], True),
    ("매주 월요일, 법정 공휴일", ["월"], True),
    ("매주 월요일 및 법정공휴일, 근로자의 날", ["월"], True),
    ("매주 일, 월, 화 및 법정공휴일", ["월", "화", "일"], True),
    ("해당없음", [], False),
])
def test_rest(text, weekly, holiday):
    assert parse_rest(text) == (weekly, holiday)


def test_library_hours_row():
    row = {"RECSROOM_OPEN_TM_INFO": CASES["서현"][0], "RECSROOM_REST_DE_INFO": "매주 금요일 및 법정공휴일"}
    h = library_hours(row, 12)
    assert (h.weekday, h.weekend, h.weekly_closed, h.holiday_closed) == ("09:00-22:00", "09:00-18:00", ["금"], True)


# ── 합치기 ──────────────────────────────────────────────────────────


def test_merge_slot_rules():
    assert merge_slot("09:00-20:00", "09:00-18:00") == ("09:00-18:00", "경기 09:00-20:00 / snlib 09:00-18:00 → 09:00-18:00 (더 좁은 쪽)")
    assert merge_slot("09:00-22:00", "09:00-22:00") == ("09:00-22:00", None)
    assert merge_slot(None, "09:00-18:00") == ("09:00-18:00", None)
    assert merge_slot("closed", None)[0] == "closed"
    assert merge_slot("09:00-18:00", "closed")[0] == "closed"
    assert merge_slot("09:00-10:00", "11:00-12:00")[0] == "closed"


def test_merge_union_and_missing_gg():
    gg_row = {"RECSROOM_OPEN_TM_INFO": CASES["논골"][0], "RECSROOM_REST_DE_INFO": "매주 월요일 및 법정공휴일"}
    sn = {"loan_hours": {"weekday": "09:00-18:00", "sat": "09:00-18:00", "sun": "09:00-18:00", "holiday": None},
          "rooms_closed_weekdays": ["월"], "loan_hours_note": "종합자료실"}
    m = merge(gg_row, sn, 12)
    assert m["loan_hours"] == {"weekday": "09:00-18:00", "sat": "09:00-18:00", "sun": "09:00-18:00",
                               "holiday": "closed"}
    assert m["sources"] == ["gg", "snlib"] and len(m["conflicts"]) == 1
    only_sn = merge(None, {**sn, "rooms_closed_weekdays": ["금"]}, 12)
    assert only_sn["sources"] == ["snlib"] and only_sn["rooms_closed_weekdays"] == ["금"]


# ── 공공데이터만 (D26): 경기 API에 없는 도서관은 정보나루 operatingTime ─────────

SUNAE = ("어린이자료실: 평일 09:00~18:00, 주말 09:00~18:00 / 종합자료실: 평일 09:00~22:00, 주말 09:00~18:00 / "
         "일반열람실, 노트북실 : 07:00~23:00")


def test_parse_d4l_operating_picks_loan_room():
    assert parse_d4l_operating(SUNAE) == ("09:00-22:00", "09:00-18:00")
    assert parse_d4l_operating(SUNAE, children=True) == ("09:00-18:00", "09:00-18:00")
    assert parse_d4l_operating("종합자료실: 09:00~18:00") == ("09:00-18:00", "09:00-18:00")
    assert parse_d4l_operating("일반열람실: 07:00~23:00") == (None, None)  # 열람실 시간은 대출 시간이 아니다
    assert parse_d4l_operating("") == (None, None)


def test_merge_official_only():
    gg_row = {"RECSROOM_OPEN_TM_INFO": CASES["서현"][0], "RECSROOM_REST_DE_INFO": "매주 금요일 및 법정공휴일"}
    m = merge(gg_row, None, 12)
    assert m["sources"] == ["gg"] and m["rooms_closed_weekdays"] == ["금"] and m["rooms_rest_known"]
    assert m["loan_hours"]["holiday"] == "closed" and not m["conflicts"]
    d = merge(None, None, 12, {"operatingTime": SUNAE, "closed": "매월 둘째주, 넷째주 금요일"})
    assert d["sources"] == ["d4l"] and d["rooms_closed_weekdays"] == []
    assert d["rooms_rest_known"] is False  # 정보나루에는 매주 자료실 휴실 요일 칸이 없다
    assert d["loan_hours"] == {"weekday": "09:00-22:00", "sat": "09:00-18:00", "sun": "09:00-18:00", "holiday": None}
    assert merge(None, None, 12)["sources"] == []


def test_d4l_operating_from_libsrch_payloads():
    payload = {"response": {"libs": [{"lib": {"libCode": "141672", "libName": "성남시 수내도서관",
                                              "operatingTime": SUNAE, "closed": "신정"}}]}}
    assert d4l_operating([payload, {"response": {"libs": []}}]) == {"141672": {"operatingTime": SUNAE,
                                                                                "closed": "신정"}}


# ── 호출 ────────────────────────────────────────────────────────────


def _payload(code="INFO-000", rows=None):
    return {"TBGGIBLLBR": [{"head": [{"list_total_count": len(rows or [])}, {"RESULT": {"CODE": code, "MESSAGE": "x"}}]},
                           {"row": rows or []}]}


def test_fetch_caches_and_masks(tmp_path, monkeypatch):
    monkeypatch.setenv("GG_DATA_API_KEY", "FAKE-GG-KEY-123456")
    monkeypatch.setattr(gg.time, "sleep", lambda s: None)
    calls = []

    def handler(request):
        calls.append(request)
        assert request.url.params["KEY"] == "FAKE-GG-KEY-123456" and request.url.params["SIGUN_NM"] == "성남시"
        return httpx.Response(200, json=_payload(rows=[{"LIBRRY_NM": "판교도서관"}]))

    clock = lambda: datetime(2026, 12, 1, 9, tzinfo=KST)  # noqa: E731
    rows = fetch_libraries("성남시", cache_dir=tmp_path, clock=clock, transport=httpx.MockTransport(handler))
    again = fetch_libraries("성남시", cache_dir=tmp_path, clock=clock, transport=httpx.MockTransport(handler))
    assert rows == again == [{"LIBRRY_NM": "판교도서관"}] and len(calls) == 1
    cached = next(tmp_path.rglob("*.json")).read_text(encoding="utf-8")
    assert "FAKE-GG-KEY" not in cached


def test_fetch_all_gyeonggi_pages(tmp_path, monkeypatch):
    """시군 없이 부르면 경기도 전체를 페이지를 넘겨 받는다 (pSize 1000, list_total_count까지)."""
    monkeypatch.setenv("GG_DATA_API_KEY", "FAKE-GG-KEY-123456")
    monkeypatch.setattr(gg.time, "sleep", lambda s: None)
    pages = []

    def handler(request):
        assert "SIGUN_NM" not in request.url.params and request.url.params["pSize"] == str(gg.PAGE_SIZE)
        page = int(request.url.params["pIndex"])
        pages.append(page)
        rows = [{"LIBRRY_NM": f"도서관{page}-{i}"} for i in range(2)]
        body = _payload(rows=rows)
        body["TBGGIBLLBR"][0]["head"][0]["list_total_count"] = 3
        return httpx.Response(200, json=body)

    rows = fetch_libraries(cache_dir=tmp_path, clock=lambda: datetime(2026, 12, 8, 9, tzinfo=KST),
                           transport=httpx.MockTransport(handler))
    assert pages == [1, 2] and len(rows) == 4
    assert next(tmp_path.rglob("*.json")).name == "TBGGIBLLBR_%EC%A0%84%EC%B2%B4.json"  # '전체'


def test_fetch_errors_hide_key(tmp_path, monkeypatch):
    monkeypatch.setenv("GG_DATA_API_KEY", "FAKE-GG-KEY-654321")
    monkeypatch.setattr(gg.time, "sleep", lambda s: None)

    def bad(request):
        return httpx.Response(200, json={"RESULT": {"CODE": "ERROR-290", "MESSAGE": "인증키가 유효하지 않습니다 FAKE-GG-KEY-654321"}})

    with pytest.raises(GGError) as e:
        fetch_libraries(cache_dir=tmp_path, transport=httpx.MockTransport(bad))
    assert "FAKE-GG-KEY" not in str(e.value)
    monkeypatch.delenv("GG_DATA_API_KEY")
    monkeypatch.setattr(gg, "get_setting", lambda name, default="": "")
    with pytest.raises(GGError):
        fetch_libraries(cache_dir=tmp_path / "x")
