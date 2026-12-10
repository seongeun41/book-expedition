"""간단한 마크다운(제목·표·목록·문단·굵게·코드·링크·구분선) → 인쇄용 HTML. 증빙 PDF용.
python scripts/md_to_pdf_html.py docs/evidence_sources.md docs/submission/evidence_sources.html
"""
import html, re, sys
from pathlib import Path

def inline(t):
    t = html.escape(t, quote=False)
    t = re.sub(r'`([^`]+)`', r'<code>\1</code>', t)
    t = re.sub(r'\*\*([^*]+)\*\*', r'<b>\1</b>', t)
    t = re.sub(r'\[([^\]]+)\]\((https?://[^)]+)\)', r'<a href="\2">\1</a>', t)
    t = re.sub(r'(?<![">])(https?://[^\s<),]+)', r'<a href="\1">\1</a>', t)
    return t

def convert(md):
    out, lines, i = [], md.split('\n'), 0
    while i < len(lines):
        l = lines[i]
        if l.startswith('|') and i + 1 < len(lines) and re.match(r'^\|[\s:|-]+\|$', lines[i+1].strip()):
            head = [c.strip() for c in l.strip().strip('|').split('|')]
            out.append('<table><thead><tr>' + ''.join(f'<th>{inline(c)}</th>' for c in head) + '</tr></thead><tbody>')
            i += 2
            while i < len(lines) and lines[i].startswith('|'):
                cells = [c.strip() for c in lines[i].strip().strip('|').split('|')]
                out.append('<tr>' + ''.join(f'<td>{inline(c)}</td>' for c in cells) + '</tr>')
                i += 1
            out.append('</tbody></table>'); continue
        m = re.match(r'^(#{1,4})\s+(.*)', l)
        if m:
            n = len(m.group(1)); out.append(f'<h{n}>{inline(m.group(2))}</h{n}>'); i += 1; continue
        if l.strip() == '---':
            out.append('<hr>'); i += 1; continue
        if re.match(r'^\s*([-*]|\d+\.)\s+', l):
            tag = 'ol' if re.match(r'^\s*\d+\.', l) else 'ul'
            out.append(f'<{tag}>')
            while i < len(lines) and re.match(r'^\s*([-*]|\d+\.)\s+', lines[i]):
                out.append('<li>' + inline(re.sub(r'^\s*([-*]|\d+\.)\s+', '', lines[i])) + '</li>'); i += 1
            out.append(f'</{tag}>'); continue
        if l.startswith('```'):
            i += 1; buf = []
            while i < len(lines) and not lines[i].startswith('```'):
                buf.append(html.escape(lines[i])); i += 1
            out.append('<pre>' + '\n'.join(buf) + '</pre>'); i += 1; continue
        if l.strip():
            buf = [l]; i += 1
            while i < len(lines) and lines[i].strip() and not re.match(r'^(#|\||\s*[-*]\s|\s*\d+\.\s|---|```)', lines[i]):
                buf.append(lines[i]); i += 1
            out.append('<p>' + inline(' '.join(buf)) + '</p>'); continue
        i += 1
    return '\n'.join(out)

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
body = convert(src.read_text(encoding='utf-8'))
dst.write_text(f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{src.stem}</title><style>
@page {{ size: A4; margin: 16mm 14mm; }}
body {{ font-family: 'Malgun Gothic', 'Noto Sans KR', sans-serif; font-size: 10.5pt; line-height: 1.55; color: #1c2230; }}
h1 {{ font-size: 18pt; margin: 0 0 8px; }} h2 {{ font-size: 13.5pt; margin: 22px 0 8px; border-bottom: 2px solid #2f62f0; padding-bottom: 4px; }}
h3 {{ font-size: 11.5pt; margin: 16px 0 6px; }}
table {{ border-collapse: collapse; width: 100%; margin: 8px 0 12px; font-size: 9.5pt; }}
th, td {{ border: 1px solid #cfd5df; padding: 5px 7px; vertical-align: top; text-align: left; }}
th {{ background: #eef2fb; }} code {{ font-family: Consolas, monospace; font-size: 9pt; background: #f2f3f5; padding: 0 3px; }}
a {{ color: #2f62f0; text-decoration: none; word-break: break-all; }} hr {{ border: 0; border-top: 1px solid #ddd; margin: 18px 0; }}
tr, li {{ page-break-inside: avoid; }}
</style></head><body>{body}</body></html>""", encoding='utf-8')
print('ok', dst)
