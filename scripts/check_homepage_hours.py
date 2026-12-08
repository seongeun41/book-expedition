"""도서관 홈페이지 이용시간 확인값(sources/homepage_hours.yaml)이 아직 맞는지 본다 (decisions.md D34).

페이지를 해석해 값을 바꾸지 않는다. 확인할 때 적어 둔 원문 문장(quotes)이 페이지에 그대로 있는지만 본다.
- 있으면 "변화 없음". 없으면 "다시 확인 필요" — 사람이 페이지를 보고 yaml 값을 고친 뒤 build_hours.py를 다시 돌린다.
- robots.txt가 막은 주소는 받지 않는다. 요청 사이 1.5초. 같은 날 같은 주소는 캐시(data/processed/cache/homepage/날짜/).
- 성남시도서관 홈페이지(snlib.go.kr)는 받지 않는다 (D26).

사용: .venv/Scripts/python scripts/check_homepage_hours.py [--all]   (--all: use=false 항목도 확인)
종료 코드: 0 모두 그대로, 1 다시 확인할 곳 있음, 2 받기 실패
"""
from __future__ import annotations

import argparse
import hashlib
import html
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request
import urllib.robotparser
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
YAML = ROOT / "sources" / "homepage_hours.yaml"
CACHE = ROOT / "data" / "processed" / "cache" / "homepage"
UA = "book-expedition/0.1 (library hours check; weekly)"
GAP_S = 1.5
BLOCKED_HOSTS = ("snlib.go.kr",)
KST = timezone(timedelta(hours=9))


def page_text(raw: str) -> str:
    """태그·스크립트를 지우고 공백을 하나로 줄인 본문 글자 (quotes와 같은 규칙)."""
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def missing_quotes(text: str, quotes: list[str]) -> list[str]:
    norm = re.sub(r"\s+", " ", text)
    return [q for q in quotes if re.sub(r"\s+", " ", q) not in norm]


class Fetcher:
    def __init__(self, cache_dir: pathlib.Path = CACHE, gap_s: float = GAP_S):
        self.cache_dir = cache_dir / datetime.now(KST).date().isoformat()
        self.gap_s = gap_s
        self._last = 0.0
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}

    def _wait(self) -> None:
        delay = self._last + self.gap_s - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        self._last = time.monotonic()

    def _get(self, url: str) -> str:
        self._wait()
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read().decode(r.headers.get_content_charset() or "utf-8", "replace")

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        if any(parts.netloc.endswith(h) for h in BLOCKED_HOSTS):
            return False
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                rp.parse(self._get(base + "/robots.txt").splitlines())
            except urllib.error.HTTPError as e:
                rp.parse([] if e.code == 404 else ["User-agent: *", "Disallow: /"])
            self._robots[base] = rp
        return self._robots[base].can_fetch(UA, url)

    def fetch(self, url: str) -> str:
        path = self.cache_dir / (hashlib.sha1(url.encode()).hexdigest() + ".html")
        if path.exists():
            return path.read_text(encoding="utf-8")
        if not self.allowed(url):
            raise PermissionError(f"robots.txt 또는 D26 때문에 받지 않음: {url}")
        raw = self._get(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(raw, encoding="utf-8")
        return raw


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):  # 서버 안 갱신에서는 출력이 StringIO로 바뀌어 있다
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="도서관 홈페이지 이용시간 확인값 점검 (D34)")
    ap.add_argument("--all", action="store_true", help="use=false 항목도 확인")
    args = ap.parse_args(argv)
    conf = yaml.safe_load(YAML.read_text(encoding="utf-8"))
    fetcher = Fetcher()
    changed, failed = [], []
    for e in conf["libraries"]:
        if not (e.get("use") or args.all):
            continue
        if e.get("auto_check") is False:
            print(f"자동 확인 안 함 — {e['name']}: {e.get('robots', '')} ({e['url']})")
            continue
        try:
            miss = missing_quotes(page_text(fetcher.fetch(e["url"])), e["quotes"])
        except (urllib.error.URLError, PermissionError, TimeoutError) as err:
            failed.append(e["name"])
            print(f"받기 실패 — {e['name']}: {err}")
            continue
        if miss:
            changed.append(e["name"])
            print(f"다시 확인 필요 — {e['name']}: 페이지에 없는 문장 {miss} ({e['url']})")
        else:
            print(f"변화 없음 — {e['name']}")
    print(f"확인값 기준일 {conf.get('checked_at')}. 다시 확인 {len(changed)}곳, 받기 실패 {len(failed)}곳.")
    return 2 if failed else (1 if changed else 0)


if __name__ == "__main__":
    raise SystemExit(main())
