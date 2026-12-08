"""도서관 홈페이지 확인값 (D34): 공공데이터가 없는 곳만 채우고, 페이지는 원문 문장 변화만 본다."""
from __future__ import annotations

import json
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_hours  # noqa: E402
import check_homepage_hours as chk  # noqa: E402

HP = {"library_id": "x", "name": "테스트도서관", "url": "https://example.org/hours", "use": True,
      "checked_at": "2026-12-08", "note": "자료실 9~18",
      "loan_hours": {"weekday": "09:00-18:00", "sat": "09:00-18:00", "sun": "09:00-18:00", "holiday": "closed"},
      "rooms_closed_weekdays": ["금"]}


def test_merge_uses_homepage_only_without_public_data():
    got = build_hours.merge(None, None, 12, None, hp=HP)
    assert got["sources"] == ["homepage"]
    assert got["loan_hours"]["weekday"] == "09:00-18:00"
    assert got["rooms_closed_weekdays"] == ["금"] and got["rooms_rest_known"]
    assert "https://example.org/hours" in got["homepage_note"]
    # 정보나루 자료실 시간이 있으면 홈페이지 값은 쓰지 않는다 (공공데이터 우선)
    d4l = {"operatingTime": "종합자료실: 09:00~20:00", "closed": ""}
    got2 = build_hours.merge(None, None, 12, d4l, hp=HP)
    assert "homepage" not in got2["sources"]


def test_yaml_entries_are_complete_and_snlib_excluded():
    conf = yaml.safe_load((ROOT / "sources" / "homepage_hours.yaml").read_text(encoding="utf-8"))
    for e in conf["libraries"]:
        assert e["url"].startswith("https://") and "snlib.go.kr" not in e["url"]
        assert e["quotes"] and e["terms"]
        assert set(e["loan_hours"]) == {"weekday", "sat", "sun", "holiday"}
        assert all(d in build_hours.WEEKDAY_CHARS for d in e["rooms_closed_weekdays"])
    used = build_hours.load_homepage()
    assert all(e["use"] for e in used.values())
    # robots.txt가 막은 곳은 자동 점검에서 빠진다
    assert all(e.get("auto_check") is False for e in conf["libraries"] if "gimpo.go.kr" in e["url"])


def test_page_text_and_missing_quotes():
    raw = "<html><script>x=1</script><td>자료실</td>\n<td>9:00~18:00</td> <b>매주&nbsp;금요일</b></html>"
    text = chk.page_text(raw)
    assert text == "자료실 9:00~18:00 매주 금요일"
    assert chk.missing_quotes(text, ["자료실 9:00~18:00", "매주 금요일"]) == []
    assert chk.missing_quotes(text, ["자료실 9:00~22:00"]) == ["자료실 9:00~22:00"]


def test_fetcher_refuses_snlib_and_robots_disallow(tmp_path, monkeypatch):
    f = chk.Fetcher(cache_dir=tmp_path, gap_s=0)
    assert not f.allowed("https://www.snlib.go.kr/intro/hours.do")
    monkeypatch.setattr(f, "_get", lambda url: "User-agent: *\nDisallow: /")
    assert not f.allowed("https://www.example.org/modam/contents.do")


def test_hours_file_marks_homepage_source():
    """산출물: 홈페이지 값을 쓴 도서관은 출처가 'homepage' 하나이고, 파일 출처 목록에도 적힌다."""
    data = json.loads((ROOT / "data" / "processed" / "library_hours.json").read_text(encoding="utf-8"))
    hp_ids = [k for k, v in data["libraries"].items() if "homepage" in v["sources"]]
    used = build_hours.load_homepage()
    assert set(hp_ids) <= set(used)
    if hp_ids:
        assert "homepage" in data["sources"]
        assert all(data["libraries"][k]["sources"] == ["homepage"] for k in hp_ids)


def test_official_note_mentions_homepage_only_when_used(tmp_path):
    from bookexp.service import HOMEPAGE_NOTE_PART, OFFICIAL_NOTE, hours_uses_homepage

    p = tmp_path / "h.json"
    p.write_text(json.dumps({"sources": {"gg": "x"}, "libraries": {}}), encoding="utf-8")
    assert not hours_uses_homepage(p)
    p.write_text(json.dumps({"sources": {"gg": "x", "homepage": "y"}, "libraries": {}}), encoding="utf-8")
    assert hours_uses_homepage(p)
    note = OFFICIAL_NOTE.format(checked="", homepage=HOMEPAGE_NOTE_PART)
    assert "도서관 홈페이지" in note and "임시 휴관" in note


def test_match_gg_name_contained_and_near():
    """'다원이음터도서관'(경기 API) ↔ '동탄다원이음터도서관'(표준데이터): 이름 포함 + 100 m 안이면 같은 곳."""
    master = {"m1": {"id": "m1", "std_name": "동탄다원이음터도서관", "region": "경기도 화성시",
                     "lat": 37.21054214, "lng": 127.1048231}}
    rows = [{"SIGUN_NM": "화성시", "LIBRRY_NM": "다원이음터도서관",
             "REFINE_WGS84_LAT": "37.2105318838", "REFINE_WGS84_LOGT": "127.1045096193"}]
    out, skipped = build_hours.match_gg(rows, master)
    assert out["m1"]["LIBRRY_NM"] == "다원이음터도서관" and skipped == []
    far = [{**rows[0], "REFINE_WGS84_LAT": "37.2205"}]  # 약 1 km
    out2, skipped2 = build_hours.match_gg(far, master)
    assert out2 == {} and skipped2 == ["화성시 다원이음터도서관"]
