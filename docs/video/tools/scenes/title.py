def build(scene, times, dur, PAL, start_abs, RUNS):
    cid = scene['id']
    (t1, _), (t2, _) = times
    css = f"""
#root {{ background:{PAL['accent']}; }}
.wm {{ position:absolute; left:0; right:0; top:330px; display:flex; justify-content:center; align-items:center; gap:34px; }}
.ic {{ width:150px; height:150px; border-radius:36px; background:#fff; color:{PAL['accent']}; font-size:86px; font-weight:900; display:flex; align-items:center; justify-content:center; }}
.nm {{ font-size:150px; font-weight:900; color:#fff; letter-spacing:-0.03em; }}
.sub {{ position:absolute; left:0; right:0; top:560px; text-align:center; font-size:46px; font-weight:700; color:#fff; }}
.sub b {{ background:#fff; color:{PAL['accent']}; padding:2px 14px; border-radius:10px; }}
.sm {{ position:absolute; left:0; right:0; top:660px; text-align:center; font-size:34px; font-weight:500; color:rgba(255,255,255,0.82); }}
"""
    body = (f'<div id="{cid}-wm" class="wm"><div id="{cid}-ic" class="ic">책</div><div id="{cid}-nm" class="nm">책 원정대</div></div>'
            f'<div id="{cid}-sub" class="sub"><b>출발지</b> + <b>책 이름</b> → 오늘 갈 도서관과 순서</div>'
            f'<div id="{cid}-sm" class="sm">경기도 공공도서관 <span id="{cid}-num">283</span>곳 · Be My Agent 에이전트</div>')
    js = [f'tl.fromTo("#{cid}-ic",{{scale:0,rotation:-20}},{{scale:1,rotation:0,duration:0.6,ease:"back.out(1.8)"}},0.15);',
          f'tl.fromTo("#{cid}-nm",{{opacity:0,x:40}},{{opacity:1,x:0,duration:0.6,ease:"power3.out"}},0.3);',
          f'tl.fromTo("#{cid}-sub",{{opacity:0,y:24}},{{opacity:1,y:0,duration:0.5,ease:"power3.out"}},{t1+0.6:.2f});',
          f'tl.fromTo("#{cid}-sm",{{opacity:0,y:16}},{{opacity:1,y:0,duration:0.5,ease:"power3.out"}},{t2+0.3:.2f});',
          f'const cnt={{v:0}}; tl.fromTo(cnt,{{v:0}},{{v:283,duration:2.2,ease:"power2.out",onUpdate:()=>{{document.getElementById("{cid}-num").textContent=Math.round(cnt.v);}}}},{t2+0.4:.2f});',
          f'tl.fromTo("#{cid}-wm",{{scale:1}},{{scale:1.05,duration:{dur-0.3:.2f},ease:"none"}},0.2);',
          f'tl.fromTo("#{cid}-sm",{{letterSpacing:"0em"}},{{letterSpacing:"0.04em",duration:{max(1,dur-t2-0.8):.2f},ease:"none"}},{t2+0.8:.2f});']
    return css, body, '\n'.join(js), [('whoosh', start_abs + 0.05)]
