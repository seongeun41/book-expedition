"""script.json의 줄마다 ElevenLabs TTS → assets/audio/vo/<id>.wav (atempo 1.1) + 길이·어절 시각 → vo.json"""
import json, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent / 'kit'))
from audiokit import tts
FILM = Path(r'C:/Users/seongeun/Documents/book-expedition/docs/video/film')
VOICE = sys.argv[1] if len(sys.argv) > 1 else 'm3gJBS8OofDJfycyA2Ip'  # Taehyung
TEMPO = 1.1
script = json.loads((FILM / 'script.json').read_text(encoding='utf-8'))
lines = [(s['id'], b) for s in script['scenes'] for b in s['beats']]
out = FILM / 'assets/audio/vo'; out.mkdir(parents=True, exist_ok=True)
res = {}
for i, (sid, b) in enumerate(lines):
    say = b.get('say', b['cap'])
    prev = lines[i-1][1].get('say', lines[i-1][1]['cap']) if i else None
    nxt = lines[i+1][1].get('say', lines[i+1][1]['cap']) if i + 1 < len(lines) else None
    r = tts.synth(say, VOICE, project='book-expedition', model_id='eleven_v4',
                  settings={'stability': 0.5, 'similarity_boost': 0.75, 'use_speaker_boost': True},
                  previous_text=prev, next_text=nxt, video='demo')
    f = out / f"{b['id']}.wav"
    # 앞뒤 무음 정리 + 속도
    af = (f'silenceremove=start_periods=1:start_threshold=-45dB,areverse,'
          f'silenceremove=start_periods=1:start_threshold=-45dB,areverse,atempo={TEMPO}')
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', str(r['file']), '-af', af, '-ar', '44100', '-ac', '2', str(f)], check=True)
    dur = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(f)],
                               capture_output=True, text=True).stdout.strip())
    words = [{'t': w['text'], 's': round(w['start'] / TEMPO, 3), 'e': round(w['end'] / TEMPO, 3)} for w in r['words']]
    res[b['id']] = {'dur': round(dur, 3), 'cached': r['cached'], 'words': words}
    print(b['id'], f'{dur:.2f}s', 'cache' if r['cached'] else 'new', flush=True)
(FILM / 'vo.json').write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
print('total', round(sum(v['dur'] for v in res.values()), 1))
