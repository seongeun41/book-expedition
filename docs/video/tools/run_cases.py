"""운영 엔드포인트로 시연 케이스를 돌려 대화(질문·답·시간)를 JSON으로 저장한다. 키는 출력하지 않는다."""
import json, sys, time
from pathlib import Path
sys.path.insert(0, r'C:/Users/seongeun/Documents/book-expedition/scripts')
sys.path.insert(0, r'C:/Users/seongeun/Documents/book-expedition/src')
import call_agent as ca
OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
only = set(sys.argv[2:])
CASES = {
 'base': ["판교아지트. 구름빵, 어린왕자, 아몬드, 긴긴밤", "판교도서관은 왜 안 돼?", "판교어린이도서관 먼저 들렀다가 중앙도서관. 차로 갈게"],
 'same_title': ["정자역. 안녕, 구름빵, 긴긴밤", "1번", "응, 5km로 넓혀 줘"],
 'radius': ["판교역. 걸어서 1km 안. 구름빵, 어린왕자, 아몬드, 긴긴밤, 불편한 편의점", "응, 넓혀 줘"],
 'must': ["서현역. 중앙도서관은 꼭 가야 돼. 구름빵, 어린왕자, 아몬드, 긴긴밤, 불편한 편의점"],
 'future': ["12월 18일 오전 10시 판교아지트. 구름빵, 어린왕자, 아몬드, 긴긴밤, 불편한 편의점"],
 'no_origin': ["아몬드, 긴긴밤 빌리고 싶어", "판교아지트"],
 'outside': ["강남역. 구름빵, 아몬드"],
 'repeat1': ["12월 18일 오전 10시 판교아지트. 구름빵, 어린왕자, 아몬드, 긴긴밤, 불편한 편의점"],
 'repeat2': ["12월 18일 오전 10시 판교아지트. 구름빵, 어린왕자, 아몬드, 긴긴밤, 불편한 편의점"],
}
for name, msgs in CASES.items():
    if only and name not in only:
        continue
    sid = None; turns = []
    for m in msgs:
        st, resp, el = ca.call(m, sid, 240)
        text = ca.answer_text(resp) if isinstance(resp, dict) else str(resp)[:500]
        if isinstance(resp, dict):
            sid = ca.find_session_id(resp) or sid
        turns.append({'user': m, 'status': st, 'sec': round(el, 1), 'answer': text, 'at': time.strftime('%Y-%m-%d %H:%M:%S')})
        print(name, st, f'{el:.1f}s', (text or '')[:60].replace('\n', ' '), flush=True)
    (OUT / f'{name}.json').write_text(json.dumps({'case': name, 'turns': turns}, ensure_ascii=False, indent=1), encoding='utf-8')
