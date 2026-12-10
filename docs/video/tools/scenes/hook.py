def build(scene, times, dur, PAL, start_abs, RUNS):
    cid = scene['id']
    (h1, _), (h2, _), (h3, _), (h4, _) = times
    books = ['구름빵', '어린 왕자', '아몬드', '긴긴밤']
    rots = [-4, 3, -2, 5]
    css = f"""
.lbl {{ position:absolute; left:0; right:0; top:250px; text-align:center; font-size:36px; font-weight:700; color:{PAL['sub']}; letter-spacing:0.04em; }}
.slip {{ position:absolute; top:360px; width:270px; height:150px; margin-left:-135px; background:#FFFDF8; border-radius:14px;
        box-shadow:0 14px 30px rgba(60,48,20,0.16); display:flex; align-items:center; justify-content:center;
        font-size:44px; font-weight:850; color:{PAL['ink']}; border-top:10px solid {PAL['accent']}; }}
.map {{ position:absolute; left:0; top:0; width:1920px; height:1080px; }}
.pin {{ position:absolute; width:26px; height:26px; margin:-13px 0 0 -13px; border-radius:50%; background:{PAL['ink']}; border:5px solid #fff; box-shadow:0 4px 10px rgba(0,0,0,0.2); }}
.pin.start {{ background:{PAL['accent']}; width:34px; height:34px; margin:-17px 0 0 -17px; }}
.pn {{ position:absolute; font-size:30px; font-weight:800; color:{PAL['ink']}; white-space:nowrap; }}
.st {{ position:absolute; font-size:26px; font-weight:700; padding:7px 14px; border-radius:10px; white-space:nowrap; }}
.ok {{ background:#E3F4EA; color:{PAL['green']}; }}
.no {{ background:#FBE6E3; color:{PAL['red']}; }}
.stamp {{ position:absolute; left:1330px; top:820px; font-size:40px; font-weight:900; color:{PAL['red']}; border:6px solid {PAL['red']}; padding:6px 22px; border-radius:12px; background:rgba(255,255,255,0.7); }}
"""
    xs = [540, 820, 1100, 1380]
    body = [f'<div id="{cid}-lbl" class="lbl">오늘 빌려 올 책</div>']
    for i, b in enumerate(books):
        body.append(f'<div id="{cid}-s{i}" class="slip" style="left:{xs[i]}px">{b}</div>')
    # 도서관 지도 (실제 위치 관계를 단순화한 그림)
    pins = [('start', 560, 640, '판교아지트 (출발)', None),
            ('p0', 780, 520, '판교어린이도서관', ('ok', '아몬드 · 긴긴밤 대출 가능')),
            ('p1', 1000, 760, '판교도서관', ('no', '오늘 정기 휴관')),
            ('p2', 1330, 420, '중앙도서관(성남시)', ('ok', '어린 왕자 대출 가능')),
            ('p3', 1450, 720, '서현도서관', ('no', '오늘 자료실 휴실'))]
    body.append(f'<svg id="{cid}-roads" class="map" viewBox="0 0 1920 1080"><g stroke="#D9D2C2" stroke-width="10" fill="none" stroke-linecap="round">'
                '<path d="M200 700 C 600 640, 900 600, 1750 560"/><path d="M640 330 C 760 520, 900 760, 1020 980"/>'
                '<path d="M1150 300 C 1250 500, 1400 700, 1560 960"/><path d="M300 900 C 800 820, 1300 840, 1800 800"/></g></svg>')
    for pid, x, y, name, st in pins:
        body.append(f'<div id="{cid}-{pid}" class="pin {"start" if pid=="start" else ""}" style="left:{x}px;top:{y}px"></div>')
        body.append(f'<div id="{cid}-{pid}n" class="pn" style="left:{x+26}px;top:{y-66}px">{name}</div>')
        if st:
            body.append(f'<div id="{cid}-{pid}s" class="st {st[0]}" style="left:{x+26}px;top:{y-12}px">{st[1]}</div>')
    body.append(f'<div id="{cid}-stamp" class="stamp">헛걸음</div>')
    js, sfx = [], []
    js.append(f'tl.fromTo("#{cid}-lbl",{{opacity:0,y:14}},{{opacity:1,y:0,duration:0.5}},{h1});')
    for i in range(4):
        t = h1 + 0.5 + i * 0.42
        js.append(f'tl.fromTo("#{cid}-s{i}",{{opacity:0,y:-90,rotation:{rots[i]*3}}},{{opacity:1,y:0,rotation:{rots[i]},duration:0.55,ease:"back.out(1.5)"}},{t:.2f});')
        sfx.append(('paper', start_abs + t + 0.3))
    # h2: 책 종이는 위로, 지도 등장
    js.append(f'tl.to("#{cid}-lbl",{{opacity:0,duration:0.3}},{h2:.2f});')
    for i in range(4):
        js.append(f'tl.to("#{cid}-s{i}",{{y:-250,scale:0.62,duration:0.7,ease:"power3.inOut"}},{h2+0.05*i:.2f});')
    js.append(f'tl.fromTo("#{cid}-roads",{{opacity:0}},{{opacity:1,duration:0.6}},{h2+0.3:.2f});')
    for n, (pid, *_r) in enumerate(pins):
        t = h2 + 0.5 + n * 0.18
        js.append(f'tl.fromTo("#{cid}-{pid}",{{scale:0}},{{scale:1,duration:0.35,ease:"back.out(2)"}},{t:.2f});')
        js.append(f'tl.fromTo("#{cid}-{pid}n",{{opacity:0,x:-10}},{{opacity:1,x:0,duration:0.35}},{t+0.08:.2f});')
    # h3: 상태 표시
    for n, (pid, x, y, name, st) in enumerate(pins):
        if st:
            t = h3 + 0.6 + (n - 1) * 0.6
            js.append(f'tl.fromTo("#{cid}-{pid}s",{{opacity:0,scale:0.7,transformOrigin:"0% 50%"}},{{opacity:1,scale:1,duration:0.35,ease:"back.out(2)"}},{t:.2f});')
            sfx.append(('marker', start_abs + t))
    # h4: 구름빵 종이가 서현도서관으로 → 헛걸음
    js.append(f'tl.to("#{cid}-s0",{{x:{1450-540-10},y:{720-360-75-40},scale:0.55,rotation:-8,duration:0.9,ease:"power2.inOut"}},{h4+0.2:.2f});')
    js.append(f'tl.fromTo("#{cid}-stamp",{{opacity:0,scale:1.8,rotation:-10}},{{opacity:1,scale:1,rotation:-6,duration:0.3,ease:"power4.in"}},{h4+1.2:.2f});')
    js.append(f'tl.to("#{cid}-s0",{{x:"+=8",duration:0.06,yoyo:true,repeat:5}},{h4+1.5:.2f});')
    sfx.append(('paper', start_abs + h4 + 1.45))
    return css, '\n'.join(body), '\n'.join(js), sfx
