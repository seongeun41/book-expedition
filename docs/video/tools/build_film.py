"""script.json + vo.json + 실행 기록(runs/*.json) → HyperFrames 프로젝트(index.html, compositions/*.html)

화면의 답 글자는 운영 엔드포인트 실제 응답을 그대로 쓴다 (줄바꿈만 화면 폭에 맞춰 나눔).
"""
from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

FILM = Path(r'C:/Users/seongeun/Documents/book-expedition/docs/video/film')
RUNS = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / 'runs' / 'night'
FPS = 30
GAP = 0.45          # 내레이션 줄 사이 쉼
SCENE_PAD = 1.6     # 장면 끝 여유

script = json.loads((FILM / 'script.json').read_text(encoding='utf-8'))
vo = json.loads((FILM / 'vo.json').read_text(encoding='utf-8'))

FONT = """
@font-face { font-family: 'NotoKR'; src: url('assets/fonts/NotoSansKR-VF.ttf') format('truetype'); font-weight: 100 900; }
"""
PAL = dict(ground='#F3EFE6', ink='#1C2230', sub='#5B6474', faint='#737A86', accent='#2F62F0', accent2='#E8EEFF',
           mark='rgba(255,214,64,0.55)', card='#FFFFFF', line='#E4DFD3', red='#D2453B', green='#21875A')

E = html.escape


def r2(x):
    return round(x + 1e-9, 2)


# ---------- 글자 폭 추정 (줄바꿈) ----------
def char_w(c, size):
    o = ord(c)
    if 0xAC00 <= o <= 0xD7A3 or 0x3130 <= o <= 0x318F:
        return size * 0.93
    if c in '·—…“”‘’':
        return size * 0.55
    if c == ' ':
        return size * 0.28
    if c.isdigit():
        return size * 0.56
    if c.isupper():
        return size * 0.64
    if c in 'ilj.,:;!|()[]\'"':
        return size * 0.3
    return size * 0.52


def wrap(text, size, width, indent=0):
    out, cur, w = [], '', 0.0
    words = re.split(r'(\s+)', text)
    for tok in words:
        tw = sum(char_w(c, size) for c in tok)
        if w + tw > width and cur.strip():
            out.append(cur.rstrip())
            cur, w = (' ' * 0), indent
            if tok.isspace():
                continue
        if tw > width:  # 너무 긴 낱말(링크)은 글자로 자른다
            for c in tok:
                cw = char_w(c, size)
                if w + cw > width:
                    out.append(cur)
                    cur, w = '', indent
                cur += c
                w += cw
            continue
        cur += tok
        w += tw
    if cur.strip():
        out.append(cur.rstrip())
    return out or ['']


# ---------- 시간표 ----------
def beat_times(scene):
    """장면 안 내레이션 줄의 시작·끝 (장면 시작 0 기준)."""
    t = scene.get('lead', 0.5)
    res = []
    for b in scene['beats']:
        d = vo[b['id']]['dur']
        res.append((r2(t), r2(t + d)))
        t += d + b.get('after', 1.9 if 'send' in b else GAP)
    return res, r2(t - GAP + scene.get('tail', SCENE_PAD))


# ---------- 공통 조각 ----------
def doc_wrap(cid, dur, css, body, js):
    return f"""<template>
<style>
{FONT}
#root {{ position:absolute; inset:0; background:{PAL['ground']}; font-family:'NotoKR', sans-serif; color:{PAL['ink']}; overflow:hidden; }}
{css}
</style>
<div id="root" data-composition-id="{cid}" data-width="1920" data-height="1080" data-duration="{dur}">
{body}
</div>
<script>
const tl = gsap.timeline({{ paused: true }});
{js}
window.__timelines["{cid}"] = tl;
</script>
</template>
"""


CHAT_CSS = f"""
.lp {{ position:absolute; left:110px; top:150px; width:600px; }}
.chip {{ display:inline-block; font-size:22px; font-weight:700; letter-spacing:0.08em; color:{PAL['accent']}; background:{PAL['accent2']}; padding:8px 16px; border-radius:999px; }}
.ttl {{ margin-top:26px; font-size:60px; line-height:1.18; font-weight:850; letter-spacing:-0.02em; }}
.notes {{ margin-top:40px; }}
.note {{ position:relative; font-size:31px; line-height:1.42; font-weight:500; color:{PAL['sub']}; margin-bottom:24px; padding-left:34px; }}
.note::before {{ content:''; position:absolute; left:0; top:17px; width:14px; height:14px; border-radius:50%; background:{PAL['accent']}; }}
.note b {{ color:{PAL['ink']}; font-weight:800; }}
.card {{ position:absolute; left:770px; top:56px; width:1060px; height:860px; background:{PAL['card']}; border-radius:28px;
        box-shadow: 0 30px 70px rgba(40,34,20,0.16), 0 2px 0 rgba(0,0,0,0.03); overflow:hidden; }}
.hd {{ position:absolute; left:0; top:0; right:0; height:84px; border-bottom:1px solid {PAL['line']}; display:flex; align-items:center; padding:0 32px; background:#FBFAF7; }}
.av {{ width:44px; height:44px; border-radius:12px; background:{PAL['accent']}; color:#fff; font-weight:900; font-size:22px; display:flex; align-items:center; justify-content:center; }}
.hn {{ margin-left:16px; font-size:24px; font-weight:800; }}
.hs {{ margin-left:14px; font-size:20px; color:{PAL['faint']}; font-weight:500; }}
.live {{ margin-left:auto; font-size:20px; font-weight:700; color:{PAL['green']}; background:#E7F5EE; padding:6px 12px; border-radius:999px; }}
.vp {{ position:absolute; left:0; top:84px; right:0; bottom:0; overflow:hidden; }}
.th {{ position:absolute; left:0; top:0; width:1060px; }}
.ub {{ position:absolute; right:36px; max-width:720px; background:{PAL['accent']}; color:#fff; font-size:27px; font-weight:600; line-height:38px;
      padding:14px 26px; border-radius:24px 24px 6px 24px; white-space:normal; word-break:keep-all; }}
.ubt {{ display:block; }}
.ln {{ position:absolute; left:44px; width:980px; font-size:25px; line-height:38px; height:38px; white-space:pre; color:#2A3140; }}
.ln.h {{ font-weight:800; font-size:27px; color:{PAL['ink']}; }}
.ln.m {{ color:#6B7380; font-size:22px; }}
.xb {{ margin:6px 0 14px 0; background:#fff; border-radius:16px; padding:16px 20px; box-shadow:0 8px 24px rgba(40,34,20,0.10); font-size:25px; line-height:1.45; color:{PAL['ink']}; }}
.xb small {{ display:block; font-size:21px; color:{PAL['sub']}; font-weight:600; }}
.xb .o {{ color:{PAL['green']}; font-weight:850; }} .xb .c {{ color:{PAL['red']}; font-weight:850; }}
.mk {{ position:absolute; left:34px; height:38px; background:{PAL['mark']}; border-radius:6px; transform-origin:left center; }}
.lat {{ position:absolute; left:44px; font-size:20px; font-weight:700; color:{PAL['faint']}; }}
.dots {{ position:absolute; left:44px; width:92px; height:48px; background:#EEF0F4; border-radius:24px; display:flex; align-items:center; justify-content:center; gap:9px; }}
.dots i {{ width:11px; height:11px; border-radius:50%; background:#9AA1AC; display:block; }}
"""

LINE_H = 38
BLANK_H = 16
TEXT_W = 960
FS = 25


def head_line(s):
    return bool(re.match(r'^(A안|B안|C안|D안|못 빌리는 책|이날 뺀 도서관|확인할 점|\d+월 \d+일 \()', s))


def meta_line(s):
    return s.startswith(('※', '도서관마다 20분', '대출 가능 여부는', '도보·대중교통', '대중교통 시간은', '자동차 시간은', '도보 시간은'))


def layout_thread(turns):
    """대화 → 요소 목록과 y 위치. 반환: items, line_index(turn->[(y,text)]), height"""
    y = 36
    items = []
    lines_of = []
    for k, t in enumerate(turns):
        ut = t['user']
        uw = sum(char_w(c, 27) for c in ut)
        uh = 28 + 38 * (1 + int(uw // 640))
        items.append(('user', k, y, ut))
        y += uh + 28
        items.append(('dots', k, y))
        ans = (t['answer'] or '').replace('**', '').replace('\r', '')
        out = []
        ay = y
        for para in ans.split('\n'):
            if not para.strip():
                ay += BLANK_H
                continue
            ind = len(para) - len(para.lstrip())
            sub = para.strip()
            # 목록 기호 정리: "- " → "· "
            if sub.startswith('- '):
                sub = '· ' + sub[2:]
            pre = ' ' * ind
            size = 27 if head_line(sub) else (22 if meta_line(sub) else FS)
            for j, w in enumerate(wrap(sub, size, TEXT_W - ind * 11 - 30)):
                txt = (pre + ('   ' if j and sub.startswith(('· ', '1.', '2.', '3.')) else '') + w)
                cls = 'h' if head_line(sub) else ('m' if meta_line(sub) else '')
                out.append((ay, txt, cls))
                ay += LINE_H
        items.append(('ans', k, y, out, t.get('sec')))
        lines_of.append(out)
        y = ay + 22
        items.append(('lat', k, y, t.get('sec')))
        y += 54
    return items, lines_of, y


def find_lines(lines, pats):
    hits = []
    for p in pats:
        for i, (y, txt, _c) in enumerate(lines):
            if p in txt:
                hits.append(i)
                break
        else:
            print('  !! 찾지 못함:', p, file=sys.stderr)
    return hits


def chat_scene(scene, start_abs):
    cid = scene['id']
    run = json.loads((RUNS / f"{scene['run']}.json").read_text(encoding='utf-8'))
    turns = [run['turns'][i] for i in scene.get('turns', range(len(run['turns'])))]
    times, dur = beat_times(scene)
    items, lines_of, height = layout_thread(turns)
    vp_h = 860 - 84

    body = [f'<div class="lp"><div id="{cid}-chip" class="chip">{E(scene["chip"])}</div>'
            f'<div id="{cid}-ttl" class="ttl">{scene["title"]}</div><div class="notes">']
    for i, b in enumerate(scene['beats']):
        if b.get('note'):
            body.append(f'<div id="{cid}-n{i}" class="note">{b["note"]}</div>')
        for q, (_dl, h) in enumerate(b.get('extra', [])):
            body.append(f'<div id="{cid}-x{i}-{q}" class="xb">{h}</div>')
    body.append('</div></div>')
    ts = turns[0].get('at', '')[11:16]
    body.append(f'<div id="{cid}-card" class="card"><div class="hd"><div class="av">책</div><div class="hn">책 원정대</div>'
                f'<div class="hs">Be My Agent 운영 엔드포인트 · {E(turns[0].get("at","")[:10])} {ts}</div><div class="live">실제 응답</div></div>'
                f'<div class="vp"><div id="{cid}-th" class="th" style="height:{height}px">')
    sfx = []
    js = [f'tl.fromTo("#{cid}-chip",{{opacity:0,y:16}},{{opacity:1,y:0,duration:0.4,ease:"power3.out"}},0.1);',
          f'tl.fromTo("#{cid}-ttl",{{opacity:0,y:26}},{{opacity:1,y:0,duration:0.55,ease:"power3.out"}},0.2);',
          f'tl.fromTo("#{cid}-card",{{opacity:0,y:40,scale:0.985}},{{opacity:1,y:0,scale:1,duration:0.6,ease:"power3.out"}},0.15);',
          f'tl.to("#{cid}-card",{{scale:1.014,duration:{r2(max(1, dur-1.0))},ease:"none"}},0.8);']
    # 턴이 보이는 시각: beat의 send 지정
    send_at = {}
    for i, b in enumerate(scene['beats']):
        if 'send' in b:
            send_at[b['send']] = times[i][0] + b.get('send_off', 0.2)
    marks = []
    pre = scene.get('pre', 0)
    for it in items:
        kind, k = it[0], it[1]
        ta = send_at.get(k, 0.6)
        if k < pre:
            if kind == 'user':
                body.append(f'<div id="{cid}-u{k}" class="ub" style="top:{it[2]}px"><span class="ubt">{E(it[3])}</span></div>')
            elif kind == 'ans':
                for j, (ly, txt, cls) in enumerate(it[3]):
                    body.append(f'<div id="{cid}-a{k}-{j}" class="ln {cls}" style="top:{ly}px">{E(txt)}</div>')
            elif kind == 'lat' and it[3]:
                body.append(f'<div id="{cid}-l{k}" class="lat" style="top:{it[2]}px">실제 응답 시간 {it[3]}초</div>')
            continue
        if kind == 'user':
            y, txt = it[2], it[3]
            body.append(f'<div id="{cid}-u{k}" class="ub" style="top:{y}px"><span id="{cid}-u{k}t" class="ubt">{E(txt)}</span></div>')
            js.append(f'tl.fromTo("#{cid}-u{k}",{{opacity:0,scale:0.9,transformOrigin:"100% 100%"}},{{opacity:1,scale:1,duration:0.3,ease:"back.out(1.6)"}},{r2(ta)});')
            js.append(f'tl.fromTo("#{cid}-u{k}t",{{clipPath:"inset(0 100% 0 0)"}},{{clipPath:"inset(0 0% 0 0)",duration:{r2(min(1.1, 0.04*len(txt)+0.2))},ease:"none"}},{r2(ta+0.1)});')
            sfx.append(('send', start_abs + ta))
        elif kind == 'dots':
            y = it[2]
            body.append(f'<div id="{cid}-d{k}" class="dots" style="top:{y}px"><i></i><i></i><i></i></div>')
            js.append(f'tl.fromTo("#{cid}-d{k}",{{opacity:0}},{{opacity:1,duration:0.2}},{r2(ta+0.9)});')
            js.append(f'tl.to("#{cid}-d{k} i",{{y:-6,duration:0.22,stagger:0.1,yoyo:true,repeat:3,ease:"sine.inOut"}},{r2(ta+1.0)});')
            js.append(f'tl.to("#{cid}-d{k}",{{opacity:0,duration:0.15}},{r2(ta+1.75)});')
        elif kind == 'ans':
            y0, out = it[2], it[3]
            for j, (ly, txt, cls) in enumerate(out):
                body.append(f'<div id="{cid}-a{k}-{j}" class="ln {cls}" style="top:{ly}px">{E(txt)}</div>')
            js.append(f'tl.fromTo("#{cid}-th .a{k}",{{opacity:0,y:10}},{{opacity:1,y:0,duration:0.3,stagger:0.018,ease:"power2.out"}},{r2(ta+1.9)});')
            sfx.append(('arrive', start_abs + ta + 1.85))
        elif kind == 'lat':
            y, sec = it[2], it[3]
            if sec:
                body.append(f'<div id="{cid}-l{k}" class="lat" style="top:{y}px">실제 응답 시간 {sec}초</div>')
                js.append(f'tl.fromTo("#{cid}-l{k}",{{opacity:0}},{{opacity:1,duration:0.3}},{r2(ta+2.4)});')
    # 답 줄에 클래스 추가 (stagger 대상)
    body = [b_.replace('class="ln ', 'class="ln a{} '.format(re.search(r'-a(\d+)-', b_).group(1)), 1)
            if 'class="ln ' in b_ else b_ for b_ in body]
    body.append('</div></div></div>')

    # 스크롤·강조·노트
    cur_scroll = 0.0
    if pre:
        uy = [it[2] for it in items if it[0] == 'user' and it[1] == pre][0]
        cur_scroll = max(0, min(uy - vp_h * 0.8, height - vp_h + 20))
        js.append(f'tl.set("#{cid}-th",{{y:{-cur_scroll:.0f}}},0);')
    for i, b in enumerate(scene['beats']):
        t0, t1 = times[i]
        if b.get('note'):
            js.append(f'tl.fromTo("#{cid}-n{i}",{{opacity:0,x:-20}},{{opacity:1,x:0,duration:0.45,ease:"power3.out"}},{r2(t0+0.1)});')
        for q, (dl, _h) in enumerate(b.get('extra', [])):
            js.append(f'tl.fromTo("#{cid}-x{i}-{q}",{{opacity:0,y:16}},{{opacity:1,y:0,duration:0.45,ease:"power3.out"}},{r2(t0+dl)});')
            sfx.append(('paper', start_abs + t0 + dl))
        scrolls = []
        if 'send' in b:
            # 새 턴이 오면 사용자 말풍선이 위쪽에 오게
            k = b['send']
            uy = [it[2] for it in items if it[0] == 'user' and it[1] == k][0]
            scrolls.append((max(0, t0 + b.get('send_off', 0.2) - 0.35), max(0, uy - 40)))
        hl = b.get('hl')
        if hl:
            k = hl.get('turn', 0)
            lines = lines_of[k]
            idx = find_lines(lines, hl['find'])
            if idx:
                ys = [lines[j][0] for j in idx]
                hstart = t0 + hl.get('delay', 0.5)
                scrolls.append((hstart - 0.85 if 'send' in b else t0, max(0, min(ys) - vp_h * hl.get('at', 0.3))))
                for n, j in enumerate(idx):
                    ly, txt, cls = lines[j]
                    w = min(1000, sum(char_w(c, 27 if cls == 'h' else (22 if cls == 'm' else FS)) for c in txt) + 24)
                    mid = f'{cid}-m{i}-{n}'
                    marks.append(f'<div id="{mid}" class="mk" style="top:{ly}px;width:{w:.0f}px"></div>')
                    js.append(f'tl.fromTo("#{mid}",{{scaleX:0}},{{scaleX:1,duration:0.35,ease:"power2.out"}},{r2(hstart + 0.25*n)});')
                    if n == 0:
                        sfx.append(('marker', start_abs + hstart))
        for st, target in scrolls:
            target = min(target, max(0, height - vp_h + 20))
            if abs(target - cur_scroll) > 2:
                js.append(f'tl.to("#{cid}-th",{{y:{-target:.0f},duration:0.8,ease:"power2.inOut"}},{r2(max(0, st))});')
                cur_scroll = target
    # 형광 표시는 줄 뒤에 깔려야 하므로 th 맨 앞에 넣는다
    joined = '\n'.join(body)
    joined = joined.replace(f'style="height:{height}px">', f'style="height:{height}px">' + ''.join(marks), 1)
    return doc_wrap(cid, dur, CHAT_CSS, joined, '\n'.join(js)), dur, times, sfx


# ---------- 특수 장면 ----------
def custom_scene(scene, start_abs):
    cid = scene['id']
    times, dur = beat_times(scene)
    path = Path(__file__).parent / 'scenes' / f"{scene['kind']}.py"
    ns = {}
    exec(path.read_text(encoding='utf-8'), ns)
    css, body, js, sfx = ns['build'](scene, times, dur, PAL, start_abs, RUNS)
    return doc_wrap(cid, dur, css, body, js), dur, times, sfx


def main():
    comp = FILM / 'compositions'
    comp.mkdir(exist_ok=True)
    t = 0.0
    hosts, audios, caps, sfx_all = [], [], [], []
    for s in script['scenes']:
        if s.get('kind', 'chat') == 'chat':
            doc, dur, times, sfx = chat_scene(s, t)
        else:
            doc, dur, times, sfx = custom_scene(s, t)
        (comp / f"{s['id']}.html").write_text(doc, encoding='utf-8')
        hosts.append(f'<div id="{s["id"]}" data-composition-id="{s["id"]}" data-composition-src="compositions/{s["id"]}.html" '
                     f'data-start="{r2(t)}" data-duration="{dur}" data-track-index="1" data-track-kind="graphics" data-width="1920" data-height="1080"></div>')
        for b, (a, z) in zip(s['beats'], times):
            audios.append(f'<audio id="vo-{b["id"]}" class="clip" src="assets/audio/vo/{b["id"]}.wav" data-start="{r2(t+a)}" '
                          f'data-duration="{vo[b["id"]]["dur"]}" data-track-index="10" data-volume="1"></audio>')
            caps.append((r2(t + a), r2(t + z + 0.25), b['cap']))
        sfx_all += sfx
        if s.get('whoosh_in', True) and t > 0:
            sfx_all.append(('whoosh', max(0, t - 0.25)))
        print(f"{s['id']:>10} {t:7.2f} +{dur:6.2f}")
        t += dur
    total = r2(t)
    # 효과음
    vol = {'send': 0.55, 'arrive': 0.45, 'marker': 0.35, 'whoosh': 0.3, 'paper': 0.5, 'type': 0.3}
    import subprocess
    sdur = {}
    for nm in vol:
        out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(FILM / 'assets/audio' / f'{nm}.wav')], capture_output=True, text=True).stdout.strip()
        sdur[nm] = round(float(out) - 0.01, 2)
    lanes = {}
    for n, (name, at) in enumerate(sorted(sfx_all, key=lambda x: x[1])):
        lane = 20
        while lanes.get(lane, -1) > at:
            lane += 1
        lanes[lane] = at + sdur[name]
        audios.append(f'<audio id="sfx{n}-{name}" class="clip" src="assets/audio/{name}.wav" data-start="{r2(at)}" '
                      f'data-duration="{sdur[name]}" data-track-index="{lane}" data-volume="{vol[name]}"></audio>')
    # 자막
    cap_html = []
    for n, (a, z, c) in enumerate(caps):
        cap_html.append(f'<div id="cap{n}" class="clip cap" data-start="{a}" data-duration="{r2(z-a)}" data-track-index="2">'
                        f'<span>{E(c)}</span></div>')
    index = f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=1920, height=1080" />
<script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
<style>
{FONT}
* {{ margin:0; padding:0; box-sizing:border-box; }}
html, body {{ margin:0; width:1920px; height:1080px; overflow:hidden; background:{PAL['ground']}; }}
#root {{ position:relative; width:100%; height:100%; font-family:'NotoKR', sans-serif; }}
.cap {{ position:absolute; left:0; right:0; top:944px; text-align:center; z-index:50; }}
.cap span {{ display:inline-block; max-width:1500px; font-family:'NotoKR',sans-serif; font-size:34px; font-weight:600; line-height:1.4; color:#fff;
            background:rgba(22,26,36,0.84); padding:10px 26px; border-radius:14px; }}
</style>
</head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{total}" data-width="1920" data-height="1080">
{chr(10).join(hosts)}
<audio id="bgm" class="clip" src="assets/audio/bgm.mp3" data-start="0" data-duration="{total}" data-track-index="11" data-volume="0.16" data-fade-in="1.5" data-fade-out="3"></audio>
{chr(10).join(audios)}
{chr(10).join(cap_html)}
</div>
<script>
const tl = gsap.timeline({{ paused: true }});
window.__timelines["main"] = tl;
</script>
</body>
</html>
"""
    (FILM / 'index.html').write_text(index, encoding='utf-8')
    print('total', total)


if __name__ == '__main__':
    main()
