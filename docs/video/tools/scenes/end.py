def build(scene, times, dur, PAL, start_abs, RUNS):
    cid = scene['id']
    (z1, _), (z2, _) = times
    css = f"""
#root {{ background:{PAL['accent']}; }}
.q {{ position:absolute; left:0; right:0; top:300px; text-align:center; font-size:58px; font-weight:800; color:#fff; }}
.wm {{ position:absolute; left:0; right:0; top:450px; display:flex; justify-content:center; align-items:center; gap:30px; }}
.ic {{ width:130px; height:130px; border-radius:32px; background:#fff; color:{PAL['accent']}; font-size:74px; font-weight:900; display:flex; align-items:center; justify-content:center; }}
.nm {{ font-size:128px; font-weight:900; color:#fff; letter-spacing:-0.03em; }}
.cr {{ position:absolute; left:0; right:0; top:680px; text-align:center; font-size:28px; font-weight:600; color:rgba(255,255,255,0.85); }}
"""
    body = (f'<div id="{cid}-q" class="q">"판교아지트. 구름빵, 어린왕자, 아몬드, 긴긴밤"</div>'
            f'<div class="wm"><div id="{cid}-ic" class="ic">책</div><div id="{cid}-nm" class="nm">책 원정대</div></div>'
            f'<div id="{cid}-cr" class="cr">Be My Agent 공모전 출품작 · 경기도 공공도서관 283곳 · 공공데이터 + 카카오 길찾기</div>')
    js = [f'tl.fromTo("#{cid}-q",{{opacity:0,y:20}},{{opacity:1,y:0,duration:0.6,ease:"power3.out"}},{z1:.2f});',
          f'tl.fromTo("#{cid}-ic",{{scale:0,rotation:-20}},{{scale:1,rotation:0,duration:0.6,ease:"back.out(1.8)"}},{z2-0.2:.2f});',
          f'tl.fromTo("#{cid}-nm",{{opacity:0,x:40}},{{opacity:1,x:0,duration:0.6,ease:"power3.out"}},{z2-0.05:.2f});',
          f'tl.fromTo("#{cid}-cr",{{opacity:0}},{{opacity:1,duration:0.8}},{z2+0.8:.2f});']
    return css, body, '\n'.join(js), [('arrive', start_abs + z2)]
