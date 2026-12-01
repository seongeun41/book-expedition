"""sources/snlib.yaml의 URL 상태를 점검하고 data/processed/snlib_check.md를 쓴다.

매너:
- 호스트별 robots.txt를 먼저 받아 확인한다. 허용되지 않은 URL은 요청하지 않는다.
- 요청 사이 1초 이상 간격을 둔다.
- User-Agent는 book-expedition/0.1 (contest prototype). 개인정보를 넣지 않는다.
"""

from __future__ import annotations

import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
YAML_PATH = ROOT / "sources" / "snlib.yaml"
OUT_PATH = ROOT / "data" / "processed" / "snlib_check.md"
UA = "book-expedition/0.1 (contest prototype)"
URL_FIELDS = ["main_url", "notice_list_url", "calendar_url", "hours_url"]
INTERVAL_SEC = 1.0


def load_robots(origin: str) -> urllib.robotparser.RobotFileParser:
    rp = urllib.robotparser.RobotFileParser()
    req = urllib.request.Request(origin + "/robots.txt", headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            rp.parse(res.read().decode("utf-8", "replace").splitlines())
    except urllib.error.HTTPError as e:
        # 404면 제한 없음으로 본다. 그 밖의 오류는 전부 금지로 본다.
        if e.code == 404:
            rp.parse([])
        else:
            rp.parse(["User-agent: *", "Disallow: /"])
    except Exception:
        rp.parse(["User-agent: *", "Disallow: /"])
    return rp


def check_url(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            return str(res.status)
    except urllib.error.HTTPError as e:
        return str(e.code)
    except Exception as e:  # 네트워크 오류는 사유를 그대로 적는다
        return f"ERR {type(e).__name__}"


def main() -> int:
    cfg = yaml.safe_load(YAML_PATH.read_text(encoding="utf-8"))
    libs = cfg["libraries"]
    robots: dict[str, urllib.robotparser.RobotFileParser] = {}
    rows: list[tuple[str, str, str, str]] = []  # (library_id, field, url, status)
    last_request = 0.0
    allowed = blocked = errors = 0

    for lib in libs:
        for field in URL_FIELDS:
            url = lib.get(field)
            if not url:
                rows.append((lib["library_id"], field, "", "미확인 (null)"))
                continue
            origin = "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(url))
            if origin not in robots:
                robots[origin] = load_robots(origin)
            if not robots[origin].can_fetch(UA, url):
                blocked += 1
                rows.append((lib["library_id"], field, url, "robots.txt 금지 (요청 안 함)"))
                continue
            wait = INTERVAL_SEC - (time.monotonic() - last_request)
            if wait > 0:
                time.sleep(wait)
            status = check_url(url)
            last_request = time.monotonic()
            if status == "200":
                allowed += 1
            else:
                errors += 1
            rows.append((lib["library_id"], field, url, status))

    total_urls = sum(1 for r in rows if r[2])
    ok_libs = 0
    for lib in libs:
        lib_rows = [r for r in rows if r[0] == lib["library_id"] and r[2]]
        if lib_rows and all(r[3] == "200" for r in lib_rows):
            ok_libs += 1

    lines = [
        "# snlib 소스 URL 점검 결과",
        "",
        f"- 도서관 {len(libs)}곳, 점검 URL {total_urls}개",
        f"- 200 응답 {allowed}건, 그 밖의 응답 {errors}건, robots.txt 금지로 요청하지 않음 {blocked}건",
        f"- URL 전부 200인 도서관: {ok_libs}곳",
        "",
        "| library_id | 항목 | URL | 상태 |",
        "|---|---|---|---|",
    ]
    for lid, field, url, status in rows:
        lines.append(f"| {lid} | {field} | {url or '-'} | {status} |")
    lines.append("")
    OUT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"점검 URL {total_urls}개: 200 {allowed}, 기타 {errors}, robots 금지 {blocked}")
    return 0 if blocked == 0 and errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
