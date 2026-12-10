def build(scene, times, dur, PAL, start_abs, RUNS):
    cid = scene['id']
    (a1, _), (a2, _) = times
    css = f"""
.nd {{ position:absolute; top:250px; width:400px; height:250px; background:#fff; border-radius:24px; box-shadow:0 20px 50px rgba(40,34,20,0.12); padding:30px 34px; }}
.nd h3 {{ font-size:34px; font-weight:850; }}
.nd p {{ margin-top:12px; font-size:24px; line-height:1.5; color:{PAL['sub']}; font-weight:500; }}
.nd .tag {{ display:inline-block; font-size:20px; font-weight:800; letter-spacing:0.06em; color:{PAL['accent']}; background:{PAL['accent2']}; padding:5px 12px; border-radius:999px; margin-bottom:14px; }}
.nd.main {{ border:4px solid {PAL['accent']}; }}
.ar {{ position:absolute; top:368px; height:6px; background:{PAL['ink']}; border-radius:3px; transform-origin:left center; }}
.ar::after {{ content:''; position:absolute; right:-4px; top:-8px; border-left:16px solid {PAL['ink']}; border-top:11px solid transparent; border-bottom:11px solid transparent; }}
.ds {{ position:absolute; top:650px; height:110px; width:390px; background:#FFFDF8; border:2px solid {PAL['line']}; border-radius:18px; padding:18px 24px; }}
.ds b {{ display:block; font-size:27px; font-weight:800; }}
.ds span {{ display:block; margin-top:6px; font-size:21px; color:{PAL['sub']}; }}
.vl {{ position:absolute; left:958px; top:500px; width:5px; height:120px; background:{PAL['faint']}; transform-origin:top center; }}
.hl {{ position:absolute; left:220px; top:620px; width:1480px; height:5px; background:{PAL['faint']}; transform-origin:center; }}
"""
    nodes = [(120, '사용자', '대화창', '"판교아지트. 구름빵, 어린왕자, 아몬드, 긴긴밤"', ''),
             (760, 'Be My Agent', '에이전트', '문장을 해석해 도구에 넘김<br>도구 결과를 그대로 전달 · claude-sonnet-5-5', ''),
             (1400, 'MCP 서버 v1.4', '책 원정대 서버', '책 해석 · 소장 조회 · 휴관 판정<br>솔버(어디를 어떤 순서로)', ' main')]
    body, js, sfx = [], [], []
    for n, (x, tag, h, p, cls) in enumerate(nodes):
        body.append(f'<div id="{cid}-n{n}" class="nd{cls}" style="left:{x}px"><div class="tag">{tag}</div><h3>{h}</h3><p>{p}</p></div>')
        t = 0.3 + n * (a1 + 1.2) / 3
        js.append(f'tl.fromTo("#{cid}-n{n}",{{opacity:0,y:30}},{{opacity:1,y:0,duration:0.5,ease:"power3.out"}},{t:.2f});')
        if n:
            body.append(f'<div id="{cid}-ar{n}" class="ar" style="left:{x-120}px;width:96px"></div>')
            js.append(f'tl.fromTo("#{cid}-ar{n}",{{scaleX:0}},{{scaleX:1,duration:0.35,ease:"power2.out"}},{t-0.25:.2f});')
            sfx.append(('whoosh', start_abs + t - 0.3))
    data = [('도서관 정보나루', '책 검색 · 소장 · 대출 가능(전날 기준)'), ('전국도서관표준데이터', '도서관 목록 · 정기 휴관일'),
            ('경기데이터드림', '자료실 시간 · 자료실 휴실'), ('카카오맵 · 카카오모빌리티', '장소 검색 · 길찾기')]
    body.append(f'<div id="{cid}-vl" class="vl" style="left:1598px;top:500px"></div>')
    js.append(f'tl.fromTo("#{cid}-vl",{{scaleY:0}},{{scaleY:1,duration:0.3}},{a2:.2f});')
    for n, (b, s) in enumerate(data):
        x = 120 + n * 430
        body.append(f'<div id="{cid}-d{n}" class="ds" style="left:{x}px"><b>{b}</b><span>{s}</span></div>')
        t = a2 + 0.3 + n * 1.25
        js.append(f'tl.fromTo("#{cid}-d{n}",{{opacity:0,y:24}},{{opacity:1,y:0,duration:0.45,ease:"power3.out"}},{t:.2f});')
        sfx.append(('paper', start_abs + t))
    return css, '\n'.join(body), '\n'.join(js), sfx
