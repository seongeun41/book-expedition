"""성남시도서관 홈페이지에서 자료실 시간과 월별 휴관을 모아 대장·설정을 채운다 (decisions.md D22).

※ D26(2026-12-02): 홈페이지 약관(정보의 제3자 제공 금지) 때문에 런타임·데이터 갱신에서 쓰지 않는다.
   도서관의 승낙을 받은 뒤에만 다시 돌린다. 그때 서비스에 넣으려면 load_runtime(closures_dir=…)과
   build_hours.py --with-snlib를 쓴다.

사용: .venv/Scripts/python scripts/crawl_snlib.py [--month 2026-12] [--no-build]

하는 일 (18곳, 요청 간 1.2초, 하루 캐시 data/processed/cache/snlib/):
 1. 도서관 메인에서 이용시간·도서관 달력·공지사항 메뉴와 'M월 휴관안내' 공지를 찾는다
 2. 이용시간 페이지 → 대출 자료실 시간(loan_hours)·매주 휴실 요일 → sources/snlib.yaml
 3. 도서관 달력(전체휴관일·자료실휴관·휴실일)을 주 출처로, 공지를 근거 링크·보완으로 써서
    data/manual/closures/{month}.yaml(대장)을 채운다
 4. scripts/build_closures.py와 같은 검증(V1~V7)으로 data/processed/closures/{month}.json·_review.md를 만든다
수집 결과 요약은 data/processed/closures/{month}_crawl.md.
"""
from __future__ import annotations

import argparse
import calendar
import json
import pathlib
import sys
from datetime import date, timedelta

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8")

import yaml  # noqa: E402

from bookexp.closures.ledger import LedgerError, build  # noqa: E402
from bookexp.closures.rules import WEEKDAY_NAMES, regular_closure_reasons  # noqa: E402
from bookexp.models import Library  # noqa: E402
from bookexp.snlib import (  # noqa: E402
    BASE, TEMP_KEYWORDS, SnlibClient, SnlibError, calendar_scope, discover, find_month_notice, notice_scope,
    parse_calendar, parse_hours, parse_notice, search_notices, tag_to_library, temp_notice_kind,
)

STD = ROOT / "data" / "processed" / "std_seongnam.json"
SNLIB_YAML = ROOT / "sources" / "snlib.yaml"
MANUAL = ROOT / "data" / "manual" / "closures"
OUT = ROOT / "data" / "processed" / "closures"
EMPTY_LISTS = ("closed_all", "closed_rooms", "short_hours", "special_open", "children_room_closed", "extra",
               "uncertain", "rule_exceptions")
SNLIB_HEADER = """# snlib (성남시도서관) 공공도서관 18곳 설정 (decisions.md D20·D22).
# scripts/crawl_snlib.py가 각 도서관 '이용시간·휴관일' 페이지에서 대출 자료실 시간을 읽어 채운다.
# 사용자 결정(D22)으로 공모전 기간에 한해 수집한다 (robots.txt는 전체 금지 상태). 요청 간 1초 이상, 하루 캐시.
# loan_hours: "HH:MM-HH:MM" | "closed" | null(미확인 → 09~18시 가정 경고). rooms_closed_weekdays: 매주 자료실 휴실 요일.
# loan_hours_source: auto(수집) | manual(사람이 고침 — 수집기가 덮어쓰지 않음).
"""


def target_libraries() -> list[Library]:
    rows = json.loads(STD.read_text(encoding="utf-8"))
    return [Library.model_validate(r) for r in rows if r["std_type"] == "공공도서관" and r["site_family"] == "snlib"]


def item(d: date, note: str | None = None) -> dict:
    out = {"day": d.day, "wd": WEEKDAY_NAMES[d.weekday()]}
    if note:
        out["note"] = note
    return out


def crawl(month: str, client: SnlibClient) -> tuple[dict, dict, list[str]]:
    year, mon = (int(x) for x in month.split("-"))
    ndays = calendar.monthrange(year, mon)[1]
    first, last = date(year, mon, 1), date(year, mon, ndays)
    today = client.today()
    snlib = yaml.safe_load(SNLIB_YAML.read_text(encoding="utf-8"))
    conf = {e["library_id"]: e for e in snlib["libraries"]}
    ledger: dict = {"month": month, "libraries": {}}
    report: list[str] = []
    used_notices: set[str] = set()
    list_url = None

    for lib in target_libraries():
        path, lid = lib.site_path, lib.id
        entry = conf[lid]
        try:
            links = discover(path, client.get(f"{BASE}/{path}/index.do"), mon)
            if links.month_notice is None and links.notice_list_url:
                links.month_notice = find_month_notice(client.get(links.notice_list_url), path, mon)
            entry.update(hours_url=links.hours_url, calendar_url=links.calendar_url,
                         notice_list_url=links.notice_list_url)
            list_url = list_url or (links.notice_list_url, path)
            if links.month_notice:
                used_notices.add(links.month_notice[0].split("postIdx=")[-1])

            # 자료실 시간 (사람이 고친 값은 덮어쓰지 않는다)
            hi = parse_hours(client.get(links.hours_url), mon, children_library=lib.is_children)
            if entry.get("loan_hours_source") != "manual":
                entry.update(loan_hours=hi.loan_hours, loan_hours_checked_at=today.isoformat(),
                             loan_hours_note=hi.note or None, rooms_closed_weekdays=hi.weekly_rooms_closed,
                             loan_hours_source="auto")
            weekly = list(entry.get("rooms_closed_weekdays") or [])

            # 달력 (주 출처)
            cal = parse_calendar(client.get(links.calendar_url))
            if (cal.year, cal.month) != (year, mon):
                raise SnlibError(f"달력이 {cal.year}-{cal.month:02d}을 보여 줌 (요청 {month})")
            days: dict[date, tuple[str, str]] = {}
            for day, labels in sorted(cal.days.items()):
                scope = calendar_scope(labels)
                if scope:
                    days[date(year, mon, day)] = (scope, "도서관 달력: " + "·".join(labels))

            # 공지 (근거 링크·보완). 대상 달 직전 45일 안에 쓴 글만 인정
            notice_url, posted, title, notes = links.calendar_url, None, None, []
            if links.month_notice:
                nt = parse_notice(client.get(links.month_notice[0]))
                if nt.posted_at and first - timedelta(days=45) <= nt.posted_at <= last:
                    notice_url, posted, title = links.month_notice[0], nt.posted_at, nt.title or links.month_notice[1]
                    weekly = sorted(set(weekly) | set(nt.weekly_rooms_closed), key="월화수목금토일".index)
                    for m, dd, wd, content in nt.items:
                        if m != mon or not 1 <= dd <= ndays:
                            continue
                        d = date(year, mon, dd)
                        scope = notice_scope(content)
                        if scope in ("all", "rooms") and d not in days:
                            days[d] = (scope, "공지: " + content[:30])
                        elif scope in ("all", "rooms") and days[d][0] != scope:
                            notes.append(f"{dd}일: 달력은 {days[d][0]}, 공지는 {scope} — 달력을 따름")
                else:
                    notes.append(f"공지 '{links.month_notice[1]}'는 게시일({nt.posted_at})이 대상 달과 멀어 쓰지 않음")

            # 매주 자료실 휴실 요일인데 달력·공지에 없는 날 (이용시간 안내 근거)
            for x in range(1, ndays + 1):
                d = date(year, mon, x)
                if WEEKDAY_NAMES[d.weekday()] in weekly and d not in days:
                    days[d] = ("rooms", f"매주 {WEEKDAY_NAMES[d.weekday()]}요일 자료실 휴실(이용시간 안내)")
            # 표준데이터 정기 규칙상 휴관인데 달력에 없는 날 (보수적으로 휴관 유지, 되읽기에 표시)
            for x in range(1, ndays + 1):
                d = date(year, mon, x)
                if regular_closure_reasons(lib, d) and (d not in days or days[d][0] != "all"):
                    prev = days.get(d)
                    days[d] = ("all", "정기 규칙(표준데이터), 달력 표시 " + (prev[0] if prev else "없음"))

            led = {k: [] for k in EMPTY_LISTS}
            led.update(status="confirmed", notice_title=title, notice_url=notice_url,
                       posted_at=posted.isoformat() if posted else None, checked_at=today.isoformat(),
                       rechecked_at=None, calendar_checked=True,
                       weekly_rooms_closed=[w for w in weekly if any(
                           WEEKDAY_NAMES[date(year, mon, x).weekday()] == w for x in range(1, ndays + 1))])
            for d in sorted(days):
                scope, note = days[d]
                led["closed_all" if scope == "all" else "closed_rooms"].append(item(d, note))
            ledger["libraries"][lid] = led
            n_all, n_rooms = len(led["closed_all"]), len(led["closed_rooms"])
            report.append(f"| {lib.std_name} | {lid} | {'공지' if posted else '달력'} | {n_all} | {n_rooms} | "
                          f"{'·'.join(weekly) or '-'} | {entry['loan_hours']['weekday'] or '?'} / "
                          f"{entry['loan_hours']['sat'] or '?'} / {entry['loan_hours']['holiday'] or '?'} | "
                          f"{'; '.join(notes) or '-'} |")
        except (SnlibError, KeyError, ValueError) as e:
            ledger["libraries"][lid] = {"status": "unchecked"}
            report.append(f"| {lib.std_name} | {lid} | 실패 | - | - | - | - | {e} |")

    temp_report = temp_notices(client, list_url, ledger, used_notices, first, last)
    snlib["libraries"] = [conf[e["library_id"]] for e in snlib["libraries"]]
    return snlib, ledger, report + temp_report


def other_month(title: str, month: int) -> bool:
    """제목이 다른 달을 가리키면 True ('11월 휴관안내', '(11.7.토)'). 범위('11~12월')에 대상 달이 있으면 False."""
    import re

    t = re.sub(r"\s+", "", title)
    r = re.search(r"(\d{1,2})[~∼-](\d{1,2})월", t)
    if r:
        return not int(r.group(1)) <= month <= int(r.group(2))
    months = {int(x) for x in re.findall(r"(?<!\d)(\d{1,2})월", t)}
    months |= {int(x) for x in re.findall(r"\((\d{1,2})\.\d{1,2}", t)}
    return bool(months) and month not in months


def temp_notices(client, list_url, ledger, used, first: date, last: date) -> list[str]:
    """임시휴관·공사·점검 공지(월별 안내 밖)를 제목 검색으로 찾아 대장 extra에 넣거나 '확인 필요'로 남긴다."""
    if not list_url:
        return []
    names = {lb.id: lb.std_name for lb in target_libraries()}
    seen: dict[str, object] = {}
    for kw in TEMP_KEYWORDS:
        for n in search_notices(client, list_url[0], list_url[1], kw):
            idx = n.url.split("postIdx=")[-1]
            if idx in used or idx in seen or not n.posted_at:
                continue
            if not first - timedelta(days=45) <= n.posted_at <= last:
                continue
            if not n.tag:  # 목록 제목 앞의 도서관 표시 ('판교', '중/어')
                head, _, rest = n.title.partition(" ")
                if tag_to_library(head, names):
                    n.tag, n.title = head, rest
            if other_month(n.title, first.month):
                continue
            seen[idx] = n
    rows = []
    for idx, n in sorted(seen.items()):
        lid = tag_to_library(n.tag, names)
        kind = temp_notice_kind(n.title)
        added = []
        if lid and kind and lid in ledger["libraries"] and ledger["libraries"][lid].get("status") == "confirmed":
            led = ledger["libraries"][lid]
            have = {x["day"] for x in led["closed_all"] + led["closed_rooms"] + led["extra"]}
            nt = parse_notice(client.get(n.url))
            for m, dd, wd, content in nt.items:
                if (m, ) != (first.month, ) or not 1 <= dd <= last.day or dd in have:
                    continue
                scope = notice_scope(content) if notice_scope(content) in ("all", "rooms") else kind
                led["extra"].append({"day": dd, "wd": WEEKDAY_NAMES[date(first.year, m, dd).weekday()],
                                     "scope": scope, "note": n.title[:40], "url": n.url,
                                     "posted_at": n.posted_at.isoformat()})
                added.append(dd)
        status = f"대장에 {len(added)}일 추가" if added else "확인 필요 (날짜·범위를 자동으로 못 읽음)"
        rows.append(f"| {names.get(lid, n.tag or '?')} | {lid or '-'} | 임시 공지 | - | - | - | - | "
                    f"{n.posted_at} '{n.title[:40]}' — {status} ({n.url}) |")
    if not rows:
        rows.append(f"| (전체) | - | 임시 공지 | - | - | - | - | {first:%Y-%m} 전후 45일 안에 임시휴관·휴실·단축·공사·점검 공지 없음 |")
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="snlib 자료실 시간·월별 휴관 수집 (D22)")
    ap.add_argument("--month", default="2026-12")
    ap.add_argument("--no-build", action="store_true")
    args = ap.parse_args(argv)

    client = SnlibClient()
    snlib, ledger, report = crawl(args.month, client)
    SNLIB_YAML.write_text(SNLIB_HEADER + yaml.safe_dump(snlib, allow_unicode=True, sort_keys=False, width=200),
                          encoding="utf-8", newline="\n")
    MANUAL.mkdir(parents=True, exist_ok=True)
    head = (f"# 휴관 대장 {args.month} — scripts/crawl_snlib.py가 도서관 달력·공지·이용시간에서 자동 작성 (D22).\n"
            "# 사람이 고쳐도 된다. 고친 뒤 scripts/build_closures.py로 다시 검증한다.\n")
    (MANUAL / f"{args.month}.yaml").write_text(
        head + yaml.safe_dump(ledger, allow_unicode=True, sort_keys=False, width=200), encoding="utf-8", newline="\n")
    print(f"수집: 새 요청 {client.requests}건 (나머지는 오늘 캐시)")

    OUT.mkdir(parents=True, exist_ok=True)
    lines = [f"# snlib 수집 요약 — {args.month} (확인일 {client.today()})", "",
             "| 도서관 | id | 근거 | 전체휴관 | 자료실 휴실 | 매주 휴실 | 자료실 시간 평일/토/공휴일 | 비고 |",
             "|---|---|---|---|---|---|---|---|", *report]
    (OUT / f"{args.month}_crawl.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines[2:]))
    if args.no_build:
        return 0

    from build_closures import main as build_main  # 같은 폴더의 검증·변환기
    from build_hours import main as hours_main  # 경기데이터드림 + snlib 자료실 시간 합치기 (D23)

    hours_main(["--month", args.month, "--with-snlib"])

    return build_main(["--month", args.month])


if __name__ == "__main__":
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    raise SystemExit(main())
