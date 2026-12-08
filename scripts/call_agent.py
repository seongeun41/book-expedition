"""빌더에 배포한 에이전트 엔드포인트를 부른다 (POST <주소>/agent/v1/run).

환경 변수 (없으면 .env에서 읽는다. .env는 커밋하지 않는다)
  BMA_API_KEY    빌더에서 발급한 API 키 (출력하지 않는다)
  BMA_AGENT_URL  에이전트 릴리즈의 API 주소 (끝의 /agent/v1/run은 있어도 없어도 됨)

예
  python scripts/call_agent.py "안녕"
  python scripts/call_agent.py "첫 질문" "후속 질문"      # 두 번째부터 같은 session_id로 이어 묻기
  python scripts/call_agent.py --session <id> "후속 질문"
  python scripts/call_agent.py --save docs/endpoint_runs "..."  # 응답 JSON 저장

본문은 UTF-8 바이트로 보낸다 (PowerShell 5.1에서 한글이 깨지지 않게).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from bookexp.config import get_setting  # noqa: E402


def _endpoint() -> str:
    url = get_setting("BMA_AGENT_URL").strip().rstrip("/")
    if not url:
        sys.exit("BMA_AGENT_URL 환경 변수가 비어 있습니다 (에이전트 릴리즈의 API 주소).")
    if not url.endswith("/agent/v1/run"):
        url += "/agent/v1/run"
    return url


def _key() -> str:
    key = get_setting("BMA_API_KEY").strip()
    if not key:
        sys.exit("BMA_API_KEY 환경 변수가 비어 있습니다.")
    return key


def _mask(text: str, key: str) -> str:
    return text.replace(key, "***") if key else text


def find_session_id(obj) -> str | None:
    """응답 어디에 있든 session_id 값을 찾는다 (경로가 문서에 없어서)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "session_id" and isinstance(v, str) and v:
                return v
        for v in obj.values():
            found = find_session_id(v)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = find_session_id(v)
            if found:
                return found
    return None


def session_id_paths(obj, path: str = "$") -> list[str]:
    out: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}.{k}"
            if k == "session_id":
                out.append(p)
            out.extend(session_id_paths(v, p))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.extend(session_id_paths(v, f"{path}[{i}]"))
    return out


def answer_text(resp: dict) -> str | None:
    try:
        return resp["outputs"][0]["outputs"][0]["results"]["message"]["text"]
    except (KeyError, IndexError, TypeError):
        return None


def call(message: str, session_id: str | None, timeout: float) -> tuple[int, dict | str, float]:
    key = _key()
    body: dict = {"input_value": message, "input_type": "chat", "output_type": "chat"}
    if session_id:
        body["session_id"] = session_id
    req = urllib.request.Request(
        _endpoint(),
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={"x-api-key": key, "Content-Type": "application/json; charset=utf-8"},
    )
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8")
            status = r.status
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        status = e.code
    elapsed = time.monotonic() - start
    raw = _mask(raw, key)
    try:
        return status, json.loads(raw), elapsed
    except json.JSONDecodeError:
        return status, raw, elapsed


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("messages", nargs="+")
    ap.add_argument("--session", default=None, help="이어 물을 session_id")
    ap.add_argument("--timeout", type=float, default=180)
    ap.add_argument("--save", default=None, help="응답 JSON을 저장할 폴더")
    args = ap.parse_args()

    session = args.session
    save_dir = Path(args.save) if args.save else None
    if save_dir:
        save_dir.mkdir(parents=True, exist_ok=True)
    for i, msg in enumerate(args.messages, 1):
        status, resp, elapsed = call(msg, session, args.timeout)
        print(f"=== [{i}] {msg}")
        print(f"HTTP {status}, {elapsed:.1f}초, 보낸 session_id={session or '(없음)'}")
        if isinstance(resp, dict):
            sid = find_session_id(resp)
            print(f"응답 session_id 위치: {', '.join(session_id_paths(resp)) or '(없음)'}")
            text = answer_text(resp)
            print(text if text is not None else json.dumps(resp, ensure_ascii=False)[:2000])
            if sid:
                session = sid
        else:
            print(resp[:2000])
        if save_dir:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            (save_dir / f"{stamp}_{i}.json").write_text(
                json.dumps({"message": msg, "status": status, "elapsed_s": round(elapsed, 1),
                            "response": resp}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        print()


if __name__ == "__main__":
    main()
