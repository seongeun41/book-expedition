import json, html
def build(scene, times, dur, PAL, start_abs, RUNS):
    cid = scene['id']
    (p1, _), (p2, _) = times
    names = ['future', 'repeat1', 'repeat2']
    runs = [json.loads((RUNS / f'{n}.json').read_text(encoding='utf-8'))['turns'][0] for n in names]
    def parts(a):
        L = a['answer'].replace('**', '').split('\n')
        i = next(i for i, l in enumerate(L) if l.startswith('12월'))
        j = max(i for i, l in enumerate(L) if l.startswith('※'))
        greet = ' '.join(l for l in L[:i] if l.strip())
        core = [l for l in L[i:j + 1]]
        show = [l.strip().replace('- ', '· ', 1) for l in core if l.strip() and not l.startswith(('※', '대출 가능', '도서관마다', '반납', '   - 지금'))][:13]
        return greet, core, show
    P = [parts(r) for r in runs]
    same = P[0][1] == P[1][1] == P[2][1]
    css = f"""
.hd {{ position:absolute; left:120px; top:90px; font-size:52px; font-weight:850; }}
.hd2 {{ position:absolute; left:120px; top:162px; font-size:26px; color:{PAL['sub']}; font-weight:500; }}
.col {{ position:absolute; top:240px; width:540px; height:640px; background:#fff; border-radius:22px; box-shadow:0 20px 50px rgba(40,34,20,0.13); overflow:hidden; }}
.ch {{ height:64px; display:flex; align-items:center; padding:0 26px; font-size:22px; font-weight:800; border-bottom:1px solid {PAL['line']}; background:#FBFAF7; }}
.ch span {{ margin-left:auto; color:{PAL['faint']}; font-weight:600; font-size:18px; }}
.gr {{ margin:16px 26px 8px; font-size:17px; color:{PAL['faint']}; height:48px; overflow:hidden; line-height:24px; }}
.gr i {{ font-style:normal; font-weight:800; color:#B08A2E; margin-right:6px; }}
.ln {{ position:relative; margin:0 26px; font-size:17.5px; line-height:30px; height:30px; white-space:nowrap; overflow:hidden; color:#2A3140; }}
.eq {{ position:absolute; left:0; top:0; height:30px; width:100%; background:rgba(46,158,106,0.14); transform-origin:left center; }}
.ok {{ position:absolute; left:0; right:0; top:900px; text-align:center; font-size:34px; font-weight:850; color:{PAL['green']}; }}
"""
    body = [f'<div id="{cid}-hd" class="hd">같은 문장, 세 번</div>',
            f'<div id="{cid}-hd2" class="hd2">"12월 18일 오전 10시 판교아지트. 구름빵, 어린왕자, 아몬드, 긴긴밤, 불편한 편의점" · 각각 새 대화</div>']
    js = [f'tl.fromTo("#{cid}-hd",{{opacity:0,y:20}},{{opacity:1,y:0,duration:0.5}},0.1);',
          f'tl.fromTo("#{cid}-hd2",{{opacity:0}},{{opacity:1,duration:0.5}},0.4);']
    sfx = []
    for c, (greet, core, show) in enumerate(P):
        x = 120 + c * 570
        body.append(f'<div id="{cid}-c{c}" class="col" style="left:{x}px"><div class="ch">실행 {c+1}<span>{runs[c]["at"][11:16]} · {runs[c]["sec"]}초</span></div>'
                    f'<div class="gr"><i>인사말</i>{html.escape(greet)}</div>')
        for k, l in enumerate(show):
            body.append(f'<div class="ln"><div id="{cid}-e{c}-{k}" class="eq"></div>{html.escape(l)}</div>')
        body.append('</div>')
        t = 0.6 + c * 0.35
        js.append(f'tl.fromTo("#{cid}-c{c}",{{opacity:0,y:40}},{{opacity:1,y:0,duration:0.55,ease:"power3.out"}},{t:.2f});')
        sfx.append(('arrive', start_abs + t))
        js.append(f'tl.fromTo("#{cid}-c{c} .eq",{{scaleX:0}},{{scaleX:1,duration:0.4,stagger:0.07,ease:"power2.out"}},{p2+0.4+c*0.15:.2f});')
    body.append(f'<div id="{cid}-ok" class="ok">✓ 계획 본문 {len(P[0][1])}줄이 세 번 모두 같습니다{"" if same else " (확인 필요)"} · 다른 것은 인사말뿐</div>')
    js.append(f'tl.fromTo("#{cid}-ok",{{opacity:0,scale:0.9}},{{opacity:1,scale:1,duration:0.45,ease:"back.out(2)"}},{p2+1.8:.2f});')
    sfx.append(('marker', start_abs + p2 + 0.4))
    return css, '\n'.join(body), '\n'.join(js), sfx
