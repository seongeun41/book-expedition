"""채팅 화면 미리보기: 실제 계획 결과(text)를 휴대폰 폭 채팅 화면으로 그려 HTML·PNG로 저장한다.

- 본문 글자는 서비스 출력 `text` 그대로다 (고치거나 요약하지 않음). 스타일만 입힌다.
- 실제 모드는 오늘 하루 캐시를 쓴다 — 같은 날 이미 돌린 시나리오면 정보나루 호출 0건.
- PNG는 Edge(또는 Chrome) headless로 찍는다. 브라우저가 없으면 HTML만 만든다.

사용: .venv/Scripts/python scripts/render_preview.py [s2] [--mode live|fixture] [--out docs/screens]
"""
from __future__ import annotations

import argparse
import html
import json
import pathlib
import re
import shutil
import subprocess
import sys
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8")

from bookexp.service import TripService, load_runtime  # noqa: E402

BROWSERS = [  # Chrome 먼저 (이 PC의 Edge headless는 2026-12-08부터 빈 결과를 돌려줌)
    pathlib.Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    pathlib.Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
]
LABELS = {"못 빌리는 책", "이날 뺀 도서관", "확인할 점"}
PLAN = re.compile(r"^([A-C]안) · (.+?) — (.+)$")
WEEKDAYS = "월화수목금토일"

CSS = """
:root { color-scheme: light; --ink: #1d1d1f; --ink2: #6e6e73; --ink3: #86868b; --line: rgba(60,60,67,.14);
  --accent: #0071e3; --bg: #f5f5f7; }
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { background: linear-gradient(180deg, #fbfbfd 0%, #eeeef2 100%); }
body {
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Apple SD Gothic Neo", "Pretendard", "Noto Sans KR",
    sans-serif;
  color: var(--ink); -webkit-font-smoothing: antialiased; letter-spacing: -0.012em;
  padding: 36px 0 28px; display: flex; flex-direction: column; align-items: center;
}
.phone { width: 390px; background: var(--bg); border-radius: 44px; overflow: hidden;
  box-shadow: 0 0 0 10px #1d1d1f, 0 0 0 11px #3a3a3c, 0 30px 60px -20px rgba(0,0,0,.28); }
.bar { height: 92px; padding-top: 44px; text-align: center; font-size: 16px; font-weight: 600;
  background: rgba(245,245,247,.86); border-bottom: .5px solid var(--line); }
.bar small { display: block; font-size: 11px; font-weight: 400; color: var(--ink3); margin-top: 1px; }
main { padding: 16px 14px 26px; display: flex; flex-direction: column; gap: 10px; }
.stamp { text-align: center; font-size: 11px; color: var(--ink3); margin: 0 0 4px; }
.me { align-self: flex-end; max-width: 80%; background: var(--accent); color: #fff; font-size: 15px; line-height: 1.42;
  padding: 10px 14px; border-radius: 20px 20px 6px 20px; }
.who { font-size: 12px; color: var(--ink3); margin: 8px 0 -3px 4px; display: flex; align-items: center; gap: 6px; }
.dot { width: 18px; height: 18px; border-radius: 6px; display: inline-block;
  background: linear-gradient(140deg, #5ac8fa, #0071e3); }
.card { background: #fff; border-radius: 22px; padding: 16px 18px 14px; }
.meta { font-size: 12.5px; color: var(--ink2); }
hr { border: 0; height: .5px; background: var(--line); margin: 15px 0 14px; }
.plan { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
.plan b { font-size: 17px; font-weight: 650; letter-spacing: -0.022em; }
.plan b em { font-style: normal; color: var(--accent); margin-right: 5px; }
.plan span { font-size: 12.5px; color: var(--ink2); white-space: nowrap; font-variant-numeric: tabular-nums; }
ol.visits { list-style: none; margin-top: 12px; counter-reset: v; }
ol.visits li { position: relative; padding-left: 30px; margin-bottom: 12px; counter-increment: v; }
ol.visits li::before { content: counter(v); position: absolute; left: 0; top: 1px; width: 20px; height: 20px;
  border-radius: 10px; background: var(--bg); font-size: 11.5px; font-weight: 600; display: grid; place-items: center; }
.row { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
.lib { font-size: 15px; font-weight: 600; }
.time { font-size: 13px; color: var(--ink); font-variant-numeric: tabular-nums; white-space: nowrap; }
.books { font-size: 14px; color: #3a3a3c; margin-top: 3px; line-height: 1.45; }
.how { font-size: 12px; color: var(--ink3); margin-top: 2px; }
.note { font-size: 12.5px; color: var(--ink2); line-height: 1.5; }
.label { font-size: 12px; font-weight: 600; color: var(--ink3); margin-bottom: 9px; }
ul.items { list-style: none; }
ul.items li { margin-bottom: 9px; }
ul.items li b { display: block; font-size: 14.5px; font-weight: 600; }
ul.items li span { display: block; font-size: 13px; color: var(--ink2); margin-top: 2px; line-height: 1.45; }
p.text { font-size: 14px; line-height: 1.5; }
.foot { font-size: 11.5px; color: var(--ink3); line-height: 1.55; margin-top: 6px; }
hr + .foot { margin-top: 0; }
.link { font-size: 12px; color: var(--ink3); margin-top: 4px; word-break: break-all; }
.chips { display: flex; gap: 8px; flex-wrap: wrap; margin: 2px 0 0 2px; }
.chip { font-size: 13px; color: var(--accent); background: #fff; padding: 7px 13px; border-radius: 16px;
  box-shadow: inset 0 0 0 .5px rgba(0,113,227,.35); }
.caption { font-size: 11px; color: var(--ink3); text-align: center; margin-top: 26px; line-height: 1.6; }
"""


def _blocks(text: str) -> list[list[str]]:
    out, cur = [], []
    for line in text.rstrip().split("\n"):
        if line.strip():
            cur.append(line)
        elif cur:
            out.append(cur)
            cur = []
    return out + ([cur] if cur else [])


def _split_name(line: str) -> str:
    """'판교도서관 — 사유' → 이름 한 줄, 사유 한 줄."""
    name, sep, rest = line.partition(" — ")
    if not sep:
        return f"<b>{html.escape(line)}</b>"
    return f"<b>{html.escape(name)}</b><span>{html.escape(rest)}</span>"


def render_answer(text: str) -> str:
    """서비스 출력 text → 카드 HTML. 글자는 그대로, 덩어리 종류에 따라 스타일만 다르게."""
    parts: list[str] = []
    for i, block in enumerate(_blocks(text)):
        first = block[0]
        if re.match(r"^\d+월 \d+일 \(.\) ", first):  # 계획 첫 줄 (에이전트 인사 뒤에 와도)
            parts.append(f'<div class="meta">{html.escape(first)}</div>')
        elif i == 0:  # 에이전트 인사 등
            parts.append(f'<p class="text">{html.escape(" ".join(block))}</p>')
        elif m := PLAN.match(first):
            parts.append(f'<hr><div class="plan"><b><em>{html.escape(m.group(1))}</em>{html.escape(m.group(2))}</b>'
                         f'<span>{html.escape(m.group(3))}</span></div>')
        elif first in LABELS:
            parts.append(f'<hr><div class="label">{html.escape(first)}</div>')
            if block[1:]:  # 제목 바로 아래 붙은 항목 줄
                parts.append('<ul class="items">' + "".join(
                    f"<li>{_split_name(x[2:] if x.startswith('- ') else x)}</li>" for x in block[1:]) + "</ul>")
        elif re.match(r"^\d+\. ", first) and any(x.startswith("   - ") for x in block):
            items, cur = [], None
            for line in block:
                if re.match(r"^\d+\. ", line):
                    lib, _, when = line.split(". ", 1)[1].partition(" · ")
                    m2 = re.match(r"^(.+?) \((.+)\)$", when)  # '10:14 도착 (대중교통 14분)'
                    arrive, how = (m2.group(1), m2.group(2)) if m2 else (when, "")
                    cur = [f'<div class="row"><span class="lib">{html.escape(lib)}</span>'
                           f'<span class="time">{html.escape(arrive)}</span></div>', "",
                           f'<div class="how">{html.escape(how)}</div>' if how else "", ""]
                    items.append(cur)
                elif cur is not None and line.strip()[2:].startswith("지금 대출 가능 확인"):
                    cur[3] += f'<div class="link">{html.escape(line.strip()[2:])}</div>'  # 칸 맨 아래로
                elif cur is not None:
                    cur[1] += f'<div class="books">{html.escape(line.strip()[2:])}</div>'
            parts.append('<ol class="visits">' + "".join(f"<li>{''.join(x)}</li>" for x in items) + "</ol>")
        elif re.match(r"^\d+\. ", first):  # 동명이서 선택지
            parts.append('<ul class="items">' + "".join(f"<li>{_split_name(x)}</li>" for x in block) + "</ul>")
        elif all(x.startswith("- ") for x in block):
            parts.append('<ul class="items">' + "".join(f"<li>{_split_name(x[2:])}</li>" for x in block) + "</ul>")
        elif first.startswith(("※", "대출 가능 여부", "도서관마다", "자동차 시간", "도보", "자전거", "대중교통")):
            if not parts[-1].startswith('<div class="foot">'):
                parts.append("<hr>")  # 각주 묶음 위에 가는 선 하나
            parts.append(f'<div class="foot">{html.escape(" ".join(block))}</div>')
        elif first.startswith("반경을 ") and "넓히면" in first:  # 반경 넓히기 제안 — 따로 한 덩어리로
            parts.append(f'<hr><div class="label">반경 넓히기</div><p class="text">{html.escape(" ".join(block))}</p>')
        elif first.startswith("반납 예정"):
            parts.append(f'<div class="note">{html.escape(" ".join(block))}</div>')
        else:
            if parts and not parts[-1].startswith("<hr>") and i > 0 and "같은 제목" in first:
                parts.append("<hr>")
            parts.append(f'<p class="text">{html.escape(" ".join(block))}</p>')
    return "\n".join(parts)


def user_message(req: dict) -> str:
    d = datetime.fromisoformat(req["date"])
    books = ", ".join(b["title"] if isinstance(b, dict) else b for b in req["books"])
    origin = req["origin"]["label"] if isinstance(req["origin"], dict) else req["origin"]
    hh, mm = req.get("depart_at", "10:00").split(":")
    when = f"오전 {int(hh)}시" if int(hh) < 12 else f"오후 {int(hh) - 12 or 12}시"
    when += f" {int(mm)}분" if int(mm) else ""
    return (f"{d.month}월 {d.day}일 {WEEKDAYS[d.weekday()]}요일 {when}에 {origin}에서 출발해요. "
            f"{books} 빌리고 싶어요.")


WIDTH = 470  # 캡처 폭 (휴대폰 390 + 테두리·여백)


DEFAULT_CHIPS = ("A안으로 할게요", "판교도서관은 왜 안 돼요?", "자동차로 갈게요")
RADIUS_CHIPS = ("5km로 넓혀 줘", "A안으로 할게요")
FOLLOWUP_CHIPS = ("A안으로 할게요", "원래 순서로", "대중교통으로")


def scope_label(libraries) -> str:
    """머리줄 범위 문구: 계획 대상(in_scope) 도서관 수 그대로."""
    return f"경기도 공공도서관 {sum(1 for lb in libraries if lb.in_scope)}곳"


def page(sc: dict, text: str, say: str | None = None, chips: tuple[str, ...] = DEFAULT_CHIPS,
         scope: str = "경기도 공공도서관") -> str:
    chip_html = "".join(f'<span class="chip">{html.escape(c)}</span>' for c in chips)
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width={WIDTH}">
<title>책 원정대 — {html.escape(sc['title'])}</title><style>{CSS}</style></head>
<body>
<div class="phone">
  <div class="bar">책 원정대<small>{html.escape(scope)}</small></div>
  <main>
    <div class="stamp">오늘</div>
    <div class="me">{html.escape(say or user_message(sc['request']))}</div>
    <div class="who"><i class="dot"></i>책 원정대</div>
    <div class="card">
{render_answer(text)}
    </div>
    <div class="chips">{chip_html}</div>
  </main>
</div>
<div class="caption">본문 글자는 실제 실행 결과 그대로 · 배치와 스타일은 미리보기용<br>위 버튼은 이어서 할 말의 예시 (실제 에이전트에서는 같은 문장을 입력)</div>
<script>document.title = "H" + Math.ceil(document.documentElement.scrollHeight);</script>
</body></html>
"""


def _browser() -> str | None:
    exe = next((b for b in BROWSERS if b.exists()), None)
    return str(exe) if exe else (shutil.which("msedge") or shutil.which("chrome"))


def _run(exe: str, *args: str) -> str:
    import tempfile

    profile = pathlib.Path(tempfile.gettempdir()) / "bookexp-preview-profile"  # 사용자 브라우저와 분리
    return subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                           f"--user-data-dir={profile}", *args],
                          check=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=90).stdout


def screenshot(html_path: pathlib.Path, png_path: pathlib.Path) -> bool:
    """1차: 페이지 높이를 잰다(제목에 기록). 2차: 그 높이로 2배율 캡처."""
    exe = _browser()
    if not exe:
        print("브라우저가 없어 PNG는 건너뜀")
        return False
    url = html_path.resolve().as_uri()
    height = None
    for _ in range(3):  # Edge가 가끔 빈 DOM을 돌려준다 — 몇 번 다시 잰다
        dom = _run(exe, f"--window-size={WIDTH},900", "--virtual-time-budget=3000", "--dump-dom", url)
        m = re.search(r"<title>H(\d+)</title>", dom)
        if m:
            height = int(m.group(1))
            break
    if height is None:
        print(f"높이를 재지 못해 PNG를 만들지 않음: {html_path.name}")
        return False
    png_path.unlink(missing_ok=True)
    _run(exe, "--force-device-scale-factor=2", f"--window-size={WIDTH},{height}", "--virtual-time-budget=2000",
         f"--screenshot={png_path}", url)
    return png_path.exists()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="채팅 화면 미리보기 (HTML·PNG)")
    ap.add_argument("ids", nargs="*", default=["s2"])
    ap.add_argument("--mode", default="live")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "docs" / "screens")
    ap.add_argument("--order", help="visit_order (쉼표로 도서관 이름·id)")
    ap.add_argument("--transport", help="transport (쉼표로 walk,bike,transit,car)")
    ap.add_argument("--say", help="사용자 말풍선 문장 (기본: 요청에서 만든 문장)")
    ap.add_argument("--suffix", default="", help="파일 이름 뒤에 붙일 말 (예: order_car)")
    ap.add_argument("--text-file", type=pathlib.Path,
                    help="본문을 이 파일 글자 그대로 쓴다 (운영 엔드포인트 응답 text). 주면 서버를 계산하지 않는다")
    args = ap.parse_args(argv)
    sdir = ROOT / "tests" / "scenarios" / ("live" if args.mode == "live" else "")
    args.out.mkdir(parents=True, exist_ok=True)
    for sid in args.ids:
        sc = json.loads((sdir / f"{sid}.json").read_text(encoding="utf-8"))
        now = datetime.fromisoformat(sc["now"])
        rt = load_runtime(args.mode, clock=None if args.mode == "live" else (lambda: now))
        req = dict(sc["request"])
        if args.order:
            req["visit_order"] = [x.strip() for x in args.order.split(",")]
        if args.transport:
            req["transport"] = [x.strip() for x in args.transport.split(",")]
        if args.text_file:  # 운영 엔드포인트 응답 그대로 (에이전트의 인사·끝 질문 포함)
            text = args.text_file.read_text(encoding="utf-8").strip()
        else:
            text = TripService(rt).plan(req).text
        stem = f"{sid}_chat" + ("" if args.mode == "live" else "_fixture") + (f"_{args.suffix}" if args.suffix else "")
        html_path, png_path = args.out / f"{stem}.html", args.out / f"{stem}.png"
        html_path.write_text(page(sc, text, args.say, FOLLOWUP_CHIPS if (args.order or args.transport)
                                        else RADIUS_CHIPS if "km로 넓히면" in text else DEFAULT_CHIPS,
                                        scope_label(rt.libraries)), encoding="utf-8", newline="\n")
        ok = screenshot(html_path, png_path)
        print(f"→ {html_path.relative_to(ROOT)}" + (f", {png_path.relative_to(ROOT)}" if ok else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
