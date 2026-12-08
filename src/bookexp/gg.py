"""경기데이터드림 '경기도 공공도서관 현황' OpenAPI (TBGGIBLLBR) — 자료실·열람실 운영시간과 휴관일 (decisions.md D23).

- 호출: https://openapi.gg.go.kr/TBGGIBLLBR?KEY=…&Type=json&pIndex=1&pSize=1000 (경기도 전체, 페이지 넘김;
  SIGUN_NM=성남시처럼 시군만도 가능)
- 키: `.env`의 GG_DATA_API_KEY. 오류·로그에서 가린다.
- 하루 캐시(data/processed/cache/gg/{YYYY-MM-DD}/), 요청 간 1초 이상.
- 자료실(대출) 시간과 열람실 시간이 따로 있다: RECSROOM_* = 자료실, READROOM_* = 열람실.
"""
from __future__ import annotations

import json
import re
import ssl
import time
import urllib.parse
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Callable

import httpx

from .config import CACHE, get_setting, mask
from .models import KST

URL = "https://openapi.gg.go.kr/TBGGIBLLBR"
WEEKDAY_CHARS = "월화수목금토일"
_TIME = r"(\d{1,2}):(\d{2})\s*[~∼\-]\s*(\d{1,2}):(\d{2})"


class GGError(RuntimeError):
    pass


PAGE_SIZE = 1000  # 경기데이터드림 OpenAPI 한 페이지 최대 행 수
ALL = "전체"


def fetch_libraries(sigun: str | None = None, *, cache_dir: Path | None = None,
                    clock: Callable[[], datetime] | None = None,
                    transport: httpx.BaseTransport | None = None) -> list[dict]:
    """경기도 공공도서관 현황 행 목록. `sigun`(예: '성남시')을 주면 그 시군만, 없으면 경기도 전체(페이지를 넘김).

    같은 날 다시 부르면 캐시에서. 페이지 요청 사이 1초 이상.
    """
    now = (clock or (lambda: datetime.now(KST)))()
    day = now.astimezone(KST).date().isoformat()
    path = (cache_dir or (CACHE / "gg")) / day / f"TBGGIBLLBR_{urllib.parse.quote(sigun or ALL)}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    key = get_setting("GG_DATA_API_KEY")
    if not key:
        raise GGError("경기데이터드림 인증키(GG_DATA_API_KEY)가 없습니다")
    rows: list[dict] = []
    page = 1
    with httpx.Client(timeout=30, verify=ssl.create_default_context(), transport=transport) as c:
        while True:
            params = {"KEY": key, "Type": "json", "pIndex": page, "pSize": PAGE_SIZE}
            if sigun:
                params["SIGUN_NM"] = sigun
            try:
                r = c.get(URL, params=params)
                r.raise_for_status()
                payload = r.json()
            except (httpx.HTTPError, ValueError) as e:
                raise GGError(mask(f"경기데이터드림 호출 실패: {e!r}", [key])) from None
            time.sleep(1.0)
            body = payload.get("TBGGIBLLBR")
            if not body:
                raise GGError(mask(f"경기데이터드림 오류: {json.dumps(payload, ensure_ascii=False)[:300]}", [key]))
            head = body[0]["head"]
            code = next((h["RESULT"]["CODE"] for h in head if "RESULT" in h), "")
            if code != "INFO-000":
                raise GGError(f"경기데이터드림 응답 코드 {code}")
            total = next((int(h["list_total_count"]) for h in head if "list_total_count" in h), 0)
            got = body[1]["row"] if len(body) > 1 else []
            rows += got
            if not got or len(rows) >= total:
                break
            page += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return rows


# ── 문장 해석 ──────────────────────────────────────────────────────

_WEEKEND = re.compile(r"주말|토\s*[,·.]?\s*일(?:요일)?(?![가-힣])|토일")
_SUMMER = re.compile(r"하절기|3\s*~\s*10월")
_WINTER = re.compile(r"동절기|11\s*~\s*2월")
_LOAN = re.compile(r"종합자료실|문헌정보실|문헌실|자료공간|자료실")
_OTHER_ROOM = re.compile(r"어린이|아동|유아|기타자료실|전자|디지털|청소년공간|정보공간")


@dataclass
class GGHours:
    weekday: str | None
    weekend: str | None
    weekly_closed: list[str]
    holiday_closed: bool
    note: str


def _fmt(m: re.Match) -> str:
    return f"{int(m.group(1)):02d}:{m.group(2)}-{int(m.group(3)):02d}:{m.group(4)}"


def _spans(part: str) -> list[tuple[str, str, str]]:
    """(시간, 앞 문맥, 뒤 괄호 문맥)."""
    out = []
    for m in re.finditer(_TIME, part):
        before = part[max(0, m.start() - 14):m.start()]
        after = part[m.end():m.end() + 30]
        paren = re.match(r"\s*\(\(?([^)]*)\)", after)
        out.append((_fmt(m), before, paren.group(1) if paren else ""))
    return out


def _pick(part: str, month: int) -> str | None:
    """대출 자료실 시간. 방 이름으로 고를 수 없으면 계절이 맞는 첫 시간 (주말은 보통 모든 실 공통)."""
    winter = month in (11, 12, 1, 2)
    best = None
    for span, before, paren in _spans(part):
        ctx = before + " " + paren
        if (winter and _SUMMER.search(ctx) and not _WINTER.search(ctx)) or (
                not winter and _WINTER.search(ctx) and not _SUMMER.search(ctx)):
            continue
        best = best or span
        label = paren or before
        if _OTHER_ROOM.search(label) and not _LOAN.search(re.sub(r"어린이자료실|기타자료실|디지털자료실", "", label)):
            continue
        return span
    return best


def parse_recsroom_hours(text: str, month: int = 12) -> tuple[str | None, str | None]:
    """'평일(종합자료실 09:00-22:00 / 어린이열람실 …), 주말(… 09:00-18:00)' → (평일, 주말)."""
    t = re.sub(r"\s+", " ", text or "").strip()
    winter = month in (11, 12, 1, 2)
    # '(동절기(11~2월)는 평일,주말 9:00~18:00)' 같은 계절 덮어쓰기
    override = re.search(r"(동절기|하절기)[^)]*\)?\s*는?\s*[^0-9]{0,12}" + _TIME, t)
    if override and (override.group(1) == "동절기") == winter:
        span = _fmt(re.search(_TIME, override.group(0)))
        return span, span
    # 해당 계절이 아닌 덮어쓰기 문구는 지운다 ('(동절기(11~2월)는 평일,주말 9:00~18:00)')
    t = re.sub(r"\(\s*(?:동절기|하절기)\(?[^)]*\)?[^)]*\)", "", t)
    m = _WEEKEND.search(t)
    if m is None:
        span = _pick(t, month)
        return span, span
    weekday_part, weekend_part = t[:m.start()], t[m.end():]
    wk = _pick(weekday_part, month) if re.search(_TIME, weekday_part) else None
    we = _pick(weekend_part, month)
    return wk or we, we or wk


def parse_rest(text: str) -> tuple[list[str], bool]:
    """'매주 금요일 및 법정공휴일' → (['금'], True)."""
    t = re.sub(r"\s+", "", text or "")
    weekly: set[str] = set()
    for m in re.finditer(r"매주((?:[월화수목금토일](?:요일)?[,·및]?)+)", t):
        weekly.update(ch for ch in m.group(1).replace("요일", "") if ch in WEEKDAY_CHARS)
    return sorted(weekly, key=WEEKDAY_CHARS.index), "공휴일" in t


def library_hours(row: dict, month: int = 12) -> GGHours:
    wk, we = parse_recsroom_hours(row.get("RECSROOM_OPEN_TM_INFO", ""), month)
    weekly, holiday = parse_rest(row.get("RECSROOM_REST_DE_INFO", ""))
    note = f"자료실 {row.get('RECSROOM_OPEN_TM_INFO', '')} / 휴관 {row.get('RECSROOM_REST_DE_INFO', '')}"
    return GGHours(weekday=wk, weekend=we, weekly_closed=weekly, holiday_closed=holiday,
                   note=re.sub(r"\s+", " ", note)[:200])
