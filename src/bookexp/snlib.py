"""성남시도서관 홈페이지(snlib.go.kr) 수집과 해석 (decisions.md D22, T13′·T14′).

- 공모전 기간에 한해 사용자 결정으로 수집한다 (robots.txt는 전체 금지 상태).
- 필요한 페이지만: 도서관 메인, 이용시간·휴관일, 도서관 달력, 월별 휴관안내 공지(와 공지 목록 1쪽).
- 요청 사이 1초 이상, 하루 캐시(data/processed/cache/snlib/{YYYY-MM-DD}/), User-Agent에 개인정보 없음.
- CAPTCHA 등 차단 장치를 만나면 우회하지 않고 멈춘다.
"""
from __future__ import annotations

import hashlib
import re
import ssl
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable

import httpx
from bs4 import BeautifulSoup

from .config import CACHE
from .models import KST

BASE = "https://www.snlib.go.kr"
UA = "book-expedition/0.1 (contest prototype)"
MIN_INTERVAL = 1.2


class SnlibError(RuntimeError):
    pass


class SnlibClient:
    """하루 캐시 + 요청 간격. 같은 날 같은 URL은 다시 받지 않는다."""

    def __init__(self, cache_dir: Path | None = None, clock: Callable[[], datetime] | None = None,
                 transport: httpx.BaseTransport | None = None, interval: float = MIN_INTERVAL):
        self.clock = clock or (lambda: datetime.now(KST))
        self.cache_dir = cache_dir or (CACHE / "snlib")
        self.interval = interval
        self.requests = 0
        self._last = 0.0
        self._http = httpx.Client(headers={"User-Agent": UA}, timeout=30, follow_redirects=True,
                                  verify=ssl.create_default_context(), transport=transport)

    def today(self) -> date:
        return self.clock().astimezone(KST).date()

    def _path(self, url: str) -> Path:
        return self.cache_dir / self.today().isoformat() / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".html")

    def get(self, url: str) -> str:
        if url.startswith("/"):
            url = BASE + url
        if not url.startswith(BASE + "/"):
            raise SnlibError(f"snlib 밖의 주소는 받지 않습니다: {url}")
        path = self._path(url)
        if path.exists():
            return path.read_text(encoding="utf-8")
        wait = self.interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        r = self._http.get(url)
        self._last = time.monotonic()
        self.requests += 1
        if r.status_code != 200:
            raise SnlibError(f"HTTP {r.status_code}: {url}")
        text = r.text
        if re.search(r"captcha|자동입력 방지", text, re.I):
            raise SnlibError(f"차단 장치(CAPTCHA)로 보이는 응답 — 수집을 멈춥니다: {url}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return text


# ── 메뉴 찾기 ───────────────────────────────────────────────────────


@dataclass
class Links:
    main_url: str
    hours_url: str | None = None
    calendar_url: str | None = None
    notice_list_url: str | None = None
    month_notice: tuple[str, str] | None = None  # (상세 URL, 제목)


def _abs(href: str) -> str:
    return href if href.startswith("http") else BASE + href


def month_notice_title(title: str, month: int) -> bool:
    """'2026년 12월 판교도서관 휴관안내', '[휴관] 11~12월 …', '판교어린이도서관 12월 휴관일' 등."""
    t = re.sub(r"\s+", "", title)
    if not re.search(r"휴관|휴실", t):
        return False
    if re.search(rf"(?<!\d){month}월", t):
        return True
    m = re.search(r"(\d{1,2})[~∼-](\d{1,2})월", t)
    return bool(m and int(m.group(1)) <= month <= int(m.group(2)))


def discover(path: str, main_html: str, month: int) -> Links:
    soup = BeautifulSoup(main_html, "html.parser")
    links = Links(main_url=f"{BASE}/{path}/index.do")
    for a in soup.find_all("a", href=True):
        text, href = a.get_text(" ", strip=True), a["href"]
        if not href.startswith(f"/{path}/"):
            continue
        if links.hours_url is None and "이용시간" in text and "contents.do" in href:
            links.hours_url = _abs(href)
        elif links.calendar_url is None and "달력" in text and "calendar.do" in href:
            links.calendar_url = _abs(href)
        elif links.notice_list_url is None and text == "공지사항" and "bbsPostList" in href:
            links.notice_list_url = _abs(href)
        elif links.month_notice is None and "bbsPostDetail" in href and month_notice_title(text, month):
            links.month_notice = (_abs(href), text)
    return links


def find_month_notice(list_html: str, path: str, month: int) -> tuple[str, str] | None:
    soup = BeautifulSoup(list_html, "html.parser")
    for a in soup.find_all("a", href=True):
        text = a.get_text(" ", strip=True)
        if "bbsPostDetail" in a["href"] and month_notice_title(text, month):
            return _abs(a["href"]), text
    # 목록의 링크가 자바스크립트(postIdx만)인 경우
    for a in soup.find_all("a"):
        text = a.get_text(" ", strip=True)
        m = re.search(r"(\d{5,})", (a.get("onclick") or "") + (a.get("href") or ""))
        if m and month_notice_title(text, month):
            return f"{BASE}/{path}/20001/bbsPostDetail.do?postIdx={m.group(1)}", text
    return None


# ── 이용시간 페이지 ─────────────────────────────────────────────────

_TIME = r"(\d{1,2}:\d{2})\s*[~∼-]\s*(\d{1,2}:\d{2})"
LOAN_ROOM = re.compile(r"문헌정보실|종합자료실|일반자료실|자료열람실|어문학자료실|인문사회자료실")
CHILD_ROOM = re.compile(r"어린이|아동|유아")
WEEKDAY_CHARS = "월화수목금토일"
_WEEKLY = re.compile(r"매주\s*([월화수목금토일](?:\s*[,·ㆍ및]\s*[월화수목금토일])*)\s*요일")
_ORDINAL = re.compile(r"(첫째|둘째|셋째|넷째|다섯째)")
_SUMMER = re.compile(r"하절기|3~10월|3월~10월")
_WINTER = re.compile(r"동절기|11~2월|11월~2월")


@dataclass
class HoursInfo:
    loan_hours: dict[str, str | None]
    weekly_rooms_closed: list[str]
    note: str
    room: str = ""


def _hhmm(t: str) -> str:
    h, m = t.split(":")
    return f"{int(h):02d}:{m}"


def _span(text: str) -> str | None:
    m = re.search(_TIME, text or "")
    return f"{_hhmm(m.group(1))}-{_hhmm(m.group(2))}" if m else None


def _int_attr(cell, name: str) -> int:
    digits = re.sub(r"\D", "", str(cell.get(name, "1") or "1"))
    return int(digits) if digits else 1


def table_grids(html: str) -> list[list[list[str]]]:
    """표마다 rowspan·colspan을 펼친 격자."""
    soup = BeautifulSoup(html, "html.parser")
    grids = []
    for table in soup.find_all("table"):
        grid: list[list[str]] = []
        pending: dict[int, tuple[int, str]] = {}
        for tr in table.find_all("tr"):
            cells = tr.find_all(["th", "td"])
            row: list[str] = []
            col, i = 0, 0
            while i < len(cells) or any(c >= col for c in pending):
                if col in pending:
                    left, text = pending[col]
                    row.append(text)
                    if left <= 1:
                        del pending[col]
                    else:
                        pending[col] = (left - 1, text)
                    col += 1
                    continue
                if i >= len(cells):
                    row.append("")
                    col += 1
                    continue
                cell = cells[i]
                i += 1
                text = cell.get_text(" ", strip=True)
                cs, rs = _int_attr(cell, "colspan"), _int_attr(cell, "rowspan")
                for _ in range(cs):
                    row.append(text)
                    if rs > 1:
                        pending[col] = (rs - 1, text)
                    col += 1
            if any(row):
                grid.append(row)
        if grid:
            grids.append(grid)
    return grids


def table_rows(html: str) -> list[list[str]]:
    return [row for grid in table_grids(html) for row in grid]


def _winter(month: int) -> bool:
    return month in (11, 12, 1, 2)


def _col_kind(label: str, month: int) -> str | None:
    lb = re.sub(r"\s+", "", label)
    summer, winter = _SUMMER.search(lb), _WINTER.search(lb)
    if summer or winter:
        return "weekday" if (winter and _winter(month)) or (summer and not _winter(month)) else "skip"
    if _ORDINAL.search(lb) and re.search(r"[월화수목금토일]요일", lb):
        return "ordinal"
    if re.search(r"휴실|휴관|휴무", lb):
        return "closed"
    if re.search(r"주말|토|일요일", lb):
        return "weekend"
    if re.search(r"평일|주중", lb):
        return "weekday"
    if re.search(r"운영시간|이용시간", lb):
        return "any"
    return None


def parse_hours(html: str, month: int = 12, children_library: bool = False) -> HoursInfo:
    """대출 자료실의 요일별 시간·매주 휴실 요일·공휴일 휴실 여부를 뽑는다.

    대출 자료실 = 문헌정보실·종합자료실 등. 그런 방이 없거나 어린이도서관이면 어린이·아동 열람실.
    표가 없으면 본문의 '이용시간: … 09:00~18:00' 한 줄을 쓴다. 못 읽은 칸은 None.
    """
    slots: dict[str, str | None] = {"weekday": None, "sat": None, "sun": None, "holiday": None}
    weekly: set[str] = set()
    holiday_closed = False
    room, evidence = "", ""
    grids = table_grids(html)
    has_loan_room = any(LOAN_ROOM.search(c) and not CHILD_ROOM.search(c) for g in grids for r in g for c in r)

    best: tuple[int, int, str, dict[str, str]] | None = None
    extra_rows: list[tuple[str, dict[str, str]]] = []
    for gi, grid in enumerate(grids):
        header_rows = []
        for row in grid:
            if re.search(_TIME, " ".join(row)):
                break
            header_rows.append(row)
        width = max(len(r) for r in grid)
        labels = [" ".join(dict.fromkeys(r[c] for r in header_rows if c < len(r) and r[c])) for c in range(width)]
        kinds = [_col_kind(lb, month) for lb in labels]
        for row in grid[len(header_rows):]:
            joined = " ".join(row)
            if not re.search(_TIME, joined):
                continue
            if _winter(month) and _SUMMER.search(joined) and not _WINTER.search(joined):
                continue
            if not _winter(month) and _WINTER.search(joined) and not _SUMMER.search(joined):
                continue
            name_cells = [row[c] for c in range(len(row)) if not re.search(_TIME, row[c])
                          and (c >= len(kinds) or kinds[c] not in ("closed", "ordinal"))
                          and row[c] not in ("구분", "실별") and not _WEEKLY.search(row[c])]
            name = " ".join(dict.fromkeys(x for x in name_cells if x)) or ("전체" if not header_rows else "")
            if LOAN_ROOM.search(name) and not CHILD_ROOM.search(name):
                rank = 0
            elif CHILD_ROOM.search(name) and (children_library or not has_loan_room):
                rank = 1
            elif name in ("", "전체") and children_library:
                rank = 2
            else:
                continue
            cells: dict[str, str] = {"_row": joined}
            for c, kind in enumerate(kinds):
                if c >= len(row) or kind in (None, "skip"):
                    continue
                if kind == "closed":
                    cells["closed"] = (cells.get("closed", "") + " " + row[c]).strip()
                elif kind == "ordinal":
                    cells["ordinal"] = cells.get("ordinal", "") + f"|{labels[c]}={row[c]}"
                else:
                    cells.setdefault(kind, row[c])
            cells["_order"] = ",".join(k for k in kinds if k in ("weekday", "weekend", "any"))
            key = (rank, gi)
            if best is None or key < best[:2]:
                best = (rank, gi, name, cells)
                extra_rows = []
            elif key == best[:2] and re.sub(r"\(.*?\)", "", name) == re.sub(r"\(.*?\)", "", best[2]):
                extra_rows.append((name, cells))

    if best:
        _, _, room, cells = best
        row_text = cells["_row"]
        wk = _span(cells.get("weekday", "")) or _span(cells.get("any", ""))
        we = _span(cells.get("weekend", ""))
        m = re.search(r"평일\s*[:：]?\s*" + _TIME, row_text)
        if m:
            wk = f"{_hhmm(m.group(1))}-{_hhmm(m.group(2))}"
        m = re.search(r"(?:주말|토\s*[,·/]?\s*일요일)\s*[:：]?\s*" + _TIME, row_text)
        if m:
            we = f"{_hhmm(m.group(1))}-{_hhmm(m.group(2))}"
        times = [f"{_hhmm(a)}-{_hhmm(b)}" for a, b in re.findall(_TIME, row_text)]
        order = cells.get("_order", "")
        if wk is None and times:
            wk = times[0]
        if we is None and len(times) >= 2 and "weekday,weekend" in order:
            we = times[1]
        for name2, cells2 in extra_rows:  # '문헌정보실(평일)' / '문헌정보실(주말)'
            span2 = _span(cells2["_row"])
            if "주말" in name2 or "토" in name2:
                we = span2 or we
            elif "평일" in name2:
                wk = span2 or wk
        if "주말" in room and "평일" not in room:
            we, wk = wk, None
        we = we or wk
        slots.update(weekday=wk, sat=we, sun=we)
        closed_text = cells.get("closed", "") + " " + row_text
        evidence = row_text
        for mm in _WEEKLY.finditer(closed_text):
            weekly.update(ch for ch in mm.group(1) if ch in WEEKDAY_CHARS)
        if "공휴일" in closed_text:
            holiday_closed = True
        ords: dict[str, set[str]] = {}
        for part in cells.get("ordinal", "").split("|")[1:]:
            label, _, value = part.partition("=")
            wd = re.search(r"([월화수목금토일])요일", label)
            if wd and re.search(r"휴실|휴관", value):
                ords.setdefault(wd.group(1), set()).update(_ORDINAL.findall(label))
        for wd, found in ords.items():
            if {"첫째", "둘째", "셋째", "넷째"} <= found:  # 모든 주가 휴관·휴실이면 매주
                weekly.add(wd)
    else:
        text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
        m = re.search(r"이용시간\s*[:：]\s*[^0-9]{0,12}" + _TIME, text)
        if m:
            span = f"{_hhmm(m.group(1))}-{_hhmm(m.group(2))}"
            slots.update(weekday=span, sat=span, sun=span)
            room, evidence = "도서관 전체", m.group(0)
            if re.search(r"휴관일.{0,60}공휴일", text):
                holiday_closed = True
    page = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    for m in re.finditer(r"(?:자료실은|휴실일)[^.。]{0,20}?매주\s*([월화수목금토일](?:\s*[,·ㆍ및]\s*[월화수목금토일])*)\s*요일"
                         r"([^.。]{0,25})", page):
        weekly.update(ch for ch in m.group(1) if ch in WEEKDAY_CHARS)
        if "공휴일" in m.group(2):
            holiday_closed = True
    if holiday_closed:
        slots["holiday"] = "closed"
    note = f"{room}: {re.sub(r'\s+', ' ', evidence)[:160]}" if room else ""
    return HoursInfo(loan_hours=slots, weekly_rooms_closed=sorted(weekly, key=WEEKDAY_CHARS.index),
                     note=note, room=room)


# ── 달력 ───────────────────────────────────────────────────────────


@dataclass
class CalendarMonth:
    year: int
    month: int
    days: dict[int, list[str]]  # 일 → 표시(전체휴관일·자료실휴관 등)


CAL_LABELS = ("전체휴관", "자료실휴관", "자료실 휴관", "휴관", "휴실")


def parse_calendar(html: str) -> CalendarMonth:
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ", strip=True)
    m = re.search(r"(20\d{2})\s*년\s*(\d{1,2})\s*월", text)
    if not m:
        raise SnlibError("달력에서 연월을 찾지 못함")
    year, month = int(m.group(1)), int(m.group(2))
    days: dict[int, list[str]] = {}
    for td in soup.select("table td"):
        t = td.get_text(" ", strip=True)
        mm = re.match(r"^(\d{1,2})\b(.*)$", t)
        if not mm:
            continue
        day = int(mm.group(1))
        labels = [x for x in re.split(r"\s+", mm.group(2).replace("Today", "").strip()) if x]
        flags = [lb for lb in labels if any(k in lb for k in ("휴관", "휴실"))]
        if flags and 1 <= day <= 31:
            days[day] = flags
    return CalendarMonth(year=year, month=month, days=days)


def calendar_scope(labels: list[str]) -> str | None:
    joined = " ".join(labels)
    if "전체휴관" in joined:
        return "all"
    if "자료실" in joined or "휴실" in joined:
        return "rooms"
    if "휴관" in joined:
        return "all"
    return None


# ── 월별 휴관안내 공지 ──────────────────────────────────────────────


@dataclass
class MonthNotice:
    title: str
    posted_at: date | None
    items: list[tuple[int, int, str, str]]  # (월, 일, 요일, 내용)
    weekly_rooms_closed: list[str]
    has_image: bool


_ITEM = re.compile(r"(\d{1,2})\s*[./월]\s*(\d{1,2})\s*일?\s*\(\s*([월화수목금토일])\s*\)\s*[:：]?\s*([^\n]*)")


def parse_notice(html: str) -> MonthNotice:
    soup = BeautifulSoup(html, "html.parser")
    body = soup.select_one("#contents") or soup
    text = body.get_text("\n", strip=True)
    title = ""
    m = re.search(r"제목\n(.+)", text)
    if m:
        title = m.group(1).strip()
    posted = None
    m = re.search(r"작성일\n(\d{4}-\d{2}-\d{2})", text)
    if m:
        posted = date.fromisoformat(m.group(1))
    items = []
    for mm in _ITEM.finditer(text):
        content = mm.group(4).strip()
        # 날짜만 나열한 줄 뒤에 붙은 다음 항목(●·○ 글머리표, 다른 날짜)은 그 날의 내용이 아니다
        if re.match(r"^[,，\s]*(?:[●○■□▶※•]|\d{1,2}\s*[./])", content):
            content = ""
        items.append((int(mm.group(1)), int(mm.group(2)), mm.group(3), content))
    weekly: set[str] = set()
    for mm in re.finditer(r"매주\s*([월화수목금토일](?:\s*[,·ㆍ및]\s*[월화수목금토일])*)\s*요일[^\n]{0,20}(휴실|휴관)", text):
        weekly.update(c for c in mm.group(1) if c in WEEKDAY_CHARS)
    has_image = bool(re.search(r"\.(jpe?g|png|gif)\b", text, re.I))
    return MonthNotice(title=title, posted_at=posted, items=items,
                       weekly_rooms_closed=sorted(weekly, key=WEEKDAY_CHARS.index), has_image=has_image)


def notice_scope(content: str) -> str | None:
    c = re.sub(r"\s+", "", content)
    if "전체휴관" in c or (re.search(r"휴관", c) and "자료실" not in c and "휴실" not in c):
        return "all"
    if re.search(r"어린이(실|자료실|열람실)?휴실", c) and "자료실" not in c.replace("어린이자료실", ""):
        return "children_room"
    if "휴실" in c or "자료실" in c:
        return "rooms"
    if "단축" in c:
        return "short_hours"
    return None


# ── 임시휴관·공사·점검 공지 검색 (공지 목록의 제목 검색, 성남 전체) ─────────────

TEMP_KEYWORDS = ("임시휴관", "휴실", "단축", "공사", "점검")
FACILITY = re.compile(r"체험관|스마트도서관|열람실|라운지|주차장|강의실|북카페|세미나실|카페|무인|예약대출|엘리베이터|승강기")


@dataclass
class ListedNotice:
    tag: str          # 목록의 도서관 표시 (예: 판교, 중/어)
    title: str
    posted_at: date | None
    url: str


def search_notices(client: SnlibClient, list_url: str, path: str, keyword: str) -> list[ListedNotice]:
    """공지 목록 제목 검색 1쪽 (전체 도서관). 최신순."""
    from urllib.parse import urlencode

    q = urlencode({"manageCd": "ALL", "searchCondition": "title", "searchKeyword": keyword, "currentPageNo": 1})
    soup = BeautifulSoup(client.get(f"{list_url}?{q}"), "html.parser")
    out = []
    for tr in soup.select("table tbody tr"):
        a = tr.find("a")
        if a is None:
            continue
        m = re.search(r"(\d{5,})", (a.get("onclick") or "") + (a.get("href") or ""))
        tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        text = " ".join(tds)
        d = re.search(r"(20\d{2}-\d{2}-\d{2})", text)
        title = a.get_text(" ", strip=True)
        tag = next((t for t in tds[1:3] if t and len(t) <= 4 and t != title), "")
        if m:
            out.append(ListedNotice(tag=tag, title=title, posted_at=date.fromisoformat(d.group(1)) if d else None,
                                    url=f"{BASE}/{path}/20001/bbsPostDetail.do?postIdx={m.group(1)}"))
    return out


def tag_to_library(tag: str, names: dict[str, str]) -> str | None:
    """목록 표시('판교', '중/어')를 도서관 id로. names = {id: 표준 이름}."""
    if not tag:
        return None
    if tag.endswith("/어"):  # '중/어' = 중원어린이, '판/어' = 판교어린이
        prefix = tag[:-2]
        hits = [lid for lid, nm in names.items() if nm.startswith(prefix) and "어린이" in nm]
        return hits[0] if len(hits) == 1 else None
    return next((lid for lid, nm in names.items() if nm == tag + "도서관"), None)


def temp_notice_kind(title: str) -> str | None:
    """임시 공지 제목 → all | rooms | None(시설 일부라 대출과 무관할 수 있음: 사람이 확인)."""
    t = re.sub(r"\s+", "", title)
    if FACILITY.search(t) and "자료실" not in t:
        return None
    if "자료실" in t or "휴실" in t:
        return "rooms"
    if "휴관" in t:
        return "all"
    return None
