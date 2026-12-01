"""snlib 수집·해석 테스트 (D22). 실제 페이지 대신 관찰한 구조를 흉내 낸 작은 HTML을 쓴다 (네트워크 없음)."""
from datetime import date, datetime

import httpx
import pytest

from bookexp.models import KST
from bookexp.snlib import (
    SnlibClient, SnlibError, calendar_scope, discover, month_notice_title, notice_scope, parse_calendar,
    parse_hours, parse_notice,
)


def page(body: str) -> str:
    return f"<html><body><div id='contents'>{body}</div></body></html>"


# ── 이용시간 ────────────────────────────────────────────────────────


def test_hours_split_weekday_weekend_rows():
    """판교형: '문헌정보실(평일)'·'문헌정보실(주말)'이 다른 줄."""
    html = page("""<table>
      <tr><th>구분</th><th>운영시간</th><th>휴실 및 휴관</th></tr>
      <tr><td>문헌정보실(평일)</td><td>09:00 ~ 22:00</td><td rowspan="3">매주 금요일 및 공휴일</td></tr>
      <tr><td>문헌정보실(주말)</td><td>09:00 ~ 18:00</td></tr>
      <tr><td>어린이열람실(평일, 주말)</td><td>09:00 ~ 18:00</td></tr>
      <tr><td>일반열람실(평일, 주말)</td><td>07:00 ~ 23:00</td><td>매월 둘째,넷째 금요일</td></tr>
    </table>""")
    hi = parse_hours(html)
    assert hi.loan_hours == {"weekday": "09:00-22:00", "sat": "09:00-18:00", "sun": "09:00-18:00",
                             "holiday": "closed"}
    assert hi.weekly_rooms_closed == ["금"]


def test_hours_inline_labels_in_one_cell():
    """수내형: 한 칸에 '평일 09:00 ~ 22:00 주말 09:00 ~ 18:00'."""
    html = page("""<table><tr><th>실별</th><th>운영시간</th><th>휴실 및 휴관</th></tr>
      <tr><td>종합자료실(문헌정보실)</td><td>평일 09:00 ~ 22:00 주말 09:00 ~ 18:00</td>
          <td>매주 금요일 및 법정공휴일</td></tr></table>""")
    hi = parse_hours(html)
    assert (hi.loan_hours["weekday"], hi.loan_hours["sat"], hi.loan_hours["holiday"]) == (
        "09:00-22:00", "09:00-18:00", "closed")


def test_hours_columns_and_ordinal_mondays():
    """중앙·운중형: 평일|주말|첫째·셋째 월요일|둘째·넷째·다섯째 월요일 — 모든 월요일이 휴관·휴실이면 매주."""
    html = page("""<table><tr><th>구분</th><th>평일</th><th>주말</th><th>첫째·셋째 월요일</th>
      <th>둘째·넷째·다섯째 월요일</th></tr>
      <tr><td>일반열람실</td><td colspan="2">07:00~23:00</td><td>정기휴관</td><td>07:00~23:00</td></tr>
      <tr><td>문헌정보실</td><td>09:00~22:00</td><td>09:00~18:00</td><td>정기휴관</td><td>휴실</td></tr>
    </table>""")
    hi = parse_hours(html)
    assert (hi.loan_hours["weekday"], hi.loan_hours["sat"]) == ("09:00-22:00", "09:00-18:00")
    assert hi.loan_hours["holiday"] is None
    assert hi.weekly_rooms_closed == ["월"]


def test_hours_seasonal_columns_children_library():
    """판교어린이형: 3~10월|11~2월|토,일 — 12월은 11~2월 칸."""
    html = page("""<table><tr><th>구분</th><th>3~10월</th><th>11~2월</th><th>토,일</th><th>휴실일</th></tr>
      <tr><td>아동열람실</td><td rowspan="2">09:00 ~ 20:00</td><td rowspan="2">09:00 ~ 18:00</td>
          <td rowspan="2">09:00 ~ 18:00</td><td rowspan="2">매주 월요일,법정공휴일</td></tr>
      <tr><td>문헌정보실</td></tr></table>""")
    hi = parse_hours(html, month=12, children_library=True)
    assert hi.loan_hours == {"weekday": "09:00-18:00", "sat": "09:00-18:00", "sun": "09:00-18:00",
                             "holiday": "closed"}
    assert hi.weekly_rooms_closed == ["월"]
    assert parse_hours(html, month=5, children_library=True).loan_hours["weekday"] == "09:00-20:00"


def test_hours_text_only_and_sentence_outside_table():
    html = page("<p>이용시간: 평일,주말 09:00~18:00</p><p>휴관일 안내 매주 월요일 법정공휴일, 설날 및 추석 연휴</p>")
    hi = parse_hours(html)
    assert hi.loan_hours["weekday"] == "09:00-18:00" and hi.loan_hours["holiday"] == "closed"
    html2 = page("""<table><tr><th>구분</th><th>평일</th><th>토/일요일</th></tr>
      <tr><td>문헌정보실</td><td>09:00 ~ 20:00</td><td>09:00 ~ 18:00</td></tr></table>
      <p>자료실은 매주 월요일 및 공휴일 휴실</p>""")
    hi2 = parse_hours(html2)
    assert hi2.weekly_rooms_closed == ["월"] and hi2.loan_hours["holiday"] == "closed"


def test_hours_unknown_stays_none():
    hi = parse_hours(page("<p>안내 준비 중</p>"))
    assert hi.loan_hours == {"weekday": None, "sat": None, "sun": None, "holiday": None}


# ── 달력·공지 ──────────────────────────────────────────────────────


def test_calendar():
    html = page("""<p>2026 년 12 월</p><table>
      <tr><td>1 Today</td><td>2</td><td>3</td><td>4 자료실휴관</td><td>5</td></tr>
      <tr><td>11 전체휴관일</td><td>15 어린이 공연(16시)</td><td>18 휴실일</td></tr></table>""")
    cal = parse_calendar(html)
    assert (cal.year, cal.month) == (2026, 12)
    assert cal.days == {4: ["자료실휴관"], 11: ["전체휴관일"], 18: ["휴실일"]}
    assert [calendar_scope(cal.days[d]) for d in (4, 11, 18)] == ["rooms", "all", "rooms"]


def test_notice():
    html = page("""제목<br>판교도서관 2026년 12월 휴관안내<br>작성일<br>2026-11-24<br>26년 12월 휴관안내.jpg<br>
      12.04(금) : 자료실 휴실/일반열람실 개방<br>12.11(금) : 전체휴관<br>
      12/14(월), 12/28(월)<br>● 전체휴관: 매월 둘째, 넷째 월요일<br>
      자료실(문헌정보실, 어린이실) : 매주 금요일 및 공휴일 휴실""")
    nt = parse_notice(html)
    assert nt.title == "판교도서관 2026년 12월 휴관안내" and nt.posted_at == date(2026, 11, 24) and nt.has_image
    items = {(m, d): c for m, d, _, c in nt.items}
    assert notice_scope(items[(12, 4)]) == "rooms" and notice_scope(items[(12, 11)]) == "all"
    assert items[(12, 14)] == ""  # 날짜만 나열한 줄의 뒷부분은 내용이 아니다
    assert nt.weekly_rooms_closed == ["금"]


@pytest.mark.parametrize("title, ok", [
    ("판교도서관 2026년 12월 휴관안내", True), ("[휴관] 11~12월 고등도서관 휴관일 안내", True),
    ("판교어린이도서관 12월 휴관일", True), ("2026년 2월 휴관안내", False), ("12월 독서 프로그램 안내", False),
])
def test_month_notice_title(title, ok):
    assert month_notice_title(title, 12) is ok


def test_discover_links():
    html = """<a href="/pg/menu/10489/contents/40135/contents.do">이용시간/휴관일</a>
      <a href="/pg/menu/10535/program/30012/calendar.do">도서관달력</a>
      <a href="/pg/menu/10551/bbs/20001/bbsPostList.do">공지사항</a>
      <a href="/pg/20001/bbsPostDetail.do?postIdx=211394">판교도서관 2026년 12월 휴관안내</a>
      <a href="/sh/menu/1/contents/2/contents.do">이용시간</a>"""
    links = discover("pg", html, 12)
    assert links.hours_url.endswith("/pg/menu/10489/contents/40135/contents.do")
    assert links.calendar_url.endswith("calendar.do") and links.notice_list_url.endswith("bbsPostList.do")
    assert links.month_notice[0].endswith("postIdx=211394")


# ── 클라이언트 ──────────────────────────────────────────────────────


def test_client_daily_cache_and_guards(tmp_path):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if "captcha" in str(request.url):
            return httpx.Response(200, text="<html>자동입력 방지 문자를 입력하세요</html>")
        return httpx.Response(200, text="<html>ok</html>")

    now = datetime(2026, 12, 1, 9, tzinfo=KST)
    c = SnlibClient(tmp_path, clock=lambda: now, transport=httpx.MockTransport(handler), interval=0)
    assert c.get("/pg/index.do") == "<html>ok</html>"
    assert c.get("https://www.snlib.go.kr/pg/index.do") == "<html>ok</html>"
    assert len(calls) == 1 and c.requests == 1
    assert calls[0].startswith("https://www.snlib.go.kr/")
    with pytest.raises(SnlibError):
        c.get("https://example.com/")
    with pytest.raises(SnlibError):
        c.get("/pg/captcha.do")
    tomorrow = SnlibClient(tmp_path, clock=lambda: datetime(2026, 12, 2, 9, tzinfo=KST),
                           transport=httpx.MockTransport(handler), interval=0)
    tomorrow.get("/pg/index.do")
    assert len(calls) == 3


# ── 임시휴관·공사·점검 공지 ─────────────────────────────────────────


def test_temp_notice_helpers():
    from bookexp.snlib import tag_to_library, temp_notice_kind

    names = {"sn-pg": "판교도서관", "sn-cjw": "중원어린이도서관", "sn-gd": "고등도서관"}
    assert tag_to_library("판교", names) == "sn-pg" and tag_to_library("중/어", names) == "sn-cjw"
    assert tag_to_library("[공사]", names) is None
    assert temp_notice_kind("판교도서관 임시휴관 안내") == "all"
    assert temp_notice_kind("장서점검에 따른 자료실 임시휴관 안내") == "rooms"
    assert temp_notice_kind("AR동화체험관 임시휴관 안내") is None  # 시설 일부: 사람이 확인
    assert temp_notice_kind("황새울스마트도서관 임시휴관 안내") is None


def test_other_month_filter():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from crawl_snlib import other_month

    assert other_month("2026년 11월 운중도서관 휴관ㆍ휴실 안내", 12)
    assert other_month("[공사] 주민자치센터 타일공사 안내 (11.7.토)", 12)
    assert not other_month("[휴관] 11~12월 고등도서관 휴관일 안내", 12)
    assert not other_month("판교도서관 임시휴관 안내", 12)


def test_search_notices(tmp_path):
    from bookexp.snlib import search_notices

    html = """<table><tbody>
      <tr><td>77</td><td><a href="#javascript" onclick="javascript:fnDetail('204000'); return false;">고등 [임시휴관] 청사방수공사로 인한 임시휴관 안내</a></td><td>2026-08-10</td><td>242</td></tr>
    </tbody></table>"""
    seen = []

    def handler(request):
        seen.append(request.url)
        return httpx.Response(200, text=html)

    c = SnlibClient(tmp_path, clock=lambda: datetime(2026, 12, 1, tzinfo=KST), transport=httpx.MockTransport(handler),
                    interval=0)
    got = search_notices(c, "https://www.snlib.go.kr/pg/menu/10551/bbs/20001/bbsPostList.do", "pg", "임시휴관")
    assert got[0].posted_at == date(2026, 8, 10) and got[0].url.endswith("postIdx=204000")
    assert got[0].title.startswith("고등 [임시휴관]")
    assert seen[0].params["searchCondition"] == "title" and seen[0].params["manageCd"] == "ALL"
