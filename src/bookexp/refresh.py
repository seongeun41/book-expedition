"""서버 안에서 도는 데이터 갱신 (decisions.md D35). 코드는 바꾸지 않고 데이터만 갱신한다.

- 주간 갱신 (기본 7일마다, 서버가 뜬 뒤 첫 갱신은 BOOKEXP_REFRESH_DELAY_S초 뒤):
  1. 자료실 시간·휴관일: 경기데이터드림(GG_DATA_API_KEY) → 정보나루 → (둘 다 없는 곳만) 사람이 확인한 홈페이지 값.
     scripts/build_hours.py와 같은 코드. 실패하면 이전 파일을 그대로 둔다. 파일이 바뀌면 서버가 다음 요청부터 새 값을 쓴다.
  2. 홈페이지 확인값 점검: scripts/check_homepage_hours.py. 페이지를 해석해 값을 바꾸지 않는다 — 원문 문장이
     사라졌으면 "다시 확인 필요"로 기록만 하고 이전 값을 쓴다 (사이트 개편에 깨지지 않게). robots.txt를 지킨다.
- 아침 미리 채우기 (하루 한도 D4L_DAILY_LIMIT가 BOOKEXP_PREWARM_MIN_LIMIT 이상일 때만): 06시 이후 하루 한 번
  시연 시나리오(data/demo_requests.json)를 돌려 캐시를 채운다. 한도가 500건이면 하지 않는다 (아무도 안 물어도
  하루 한도의 3분의 1을 쓰게 되므로).
- 상태: data/processed/cache/refresh_status.json (마지막 갱신 시각·결과). 키는 기록하지 않는다.

환경 변수: BOOKEXP_REFRESH_DAYS(기본 7, 0이면 끔), BOOKEXP_REFRESH_DELAY_S(기본 300),
BOOKEXP_PREWARM_MIN_LIMIT(기본 1000).
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Callable

from .config import CACHE, DATA, ROOT, get_setting, mask
from .models import KST
from .models import KST

STATUS = CACHE / "refresh_status.json"
DEMO_REQUESTS = DATA / "demo_requests.json"
_thread: threading.Thread | None = None


def _int(name: str, default: int) -> int:
    try:
        return int(get_setting(name, str(default)))
    except ValueError:
        return default


def _log(msg: str) -> None:
    print(mask(f"[갱신 {datetime.now(KST):%Y-%m-%d %H:%M}] {msg}"), flush=True)


def load_status() -> dict[str, Any]:
    try:
        return json.loads(STATUS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_status(status: dict[str, Any]) -> None:
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATUS.with_suffix(".tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(STATUS)


def _scripts():
    path = str(ROOT / "scripts")
    if path not in sys.path:
        sys.path.insert(0, path)
    import build_hours  # noqa: PLC0415
    import check_homepage_hours  # noqa: PLC0415

    return build_hours, check_homepage_hours


def refresh_hours(now: datetime) -> dict[str, Any]:
    """자료실 시간 다시 만들기 + 홈페이지 점검. 결과 요약을 돌려준다 (예외는 잡아 기록)."""
    result: dict[str, Any] = {"at": now.isoformat(timespec="minutes")}
    build_hours, check = _scripts()
    if get_setting("GG_DATA_API_KEY"):
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                code = build_hours.main(["--month", now.strftime("%Y-%m")])
        except Exception as e:  # noqa: BLE001 — 갱신 실패는 서비스에 영향 없이 이전 파일을 쓴다
            code = -1
            buf.write(f"{type(e).__name__}: {e}")
        result["hours"] = "갱신" if code == 0 else f"실패({code}) — 이전 파일 유지"
        tail = [ln for ln in buf.getvalue().splitlines() if ln.startswith(("경기데이터드림 실패", "정보나루", "→"))]
        result["hours_log"] = mask(" / ".join(tail))[:500]
    else:
        result["hours"] = "건너뜀 — GG_DATA_API_KEY 없음 (이미지에 넣은 자료를 그대로 씀)"
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            code = check.main([])
    except Exception as e:  # noqa: BLE001
        code = -1
        buf.write(f"{type(e).__name__}: {e}")
    result["homepage_check"] = {0: "변화 없음", 1: "다시 확인 필요", 2: "받기 실패"}.get(code, f"오류({code})")
    result["homepage_log"] = mask(buf.getvalue().strip())[-800:]
    return result


def prewarm(plan: Callable[[dict], Any]) -> dict[str, Any]:
    """시연 시나리오를 한 번씩 돌려 그날 캐시를 채운다. 지난 날짜 등으로 실패한 것은 건너뛴다."""
    done, skipped = [], []
    try:
        reqs = json.loads(DEMO_REQUESTS.read_text(encoding="utf-8")).get("requests", [])
    except (OSError, ValueError):
        reqs = []
    today = datetime.now(KST).date().isoformat()
    for r in reqs:
        try:
            plan({"date": today, **r["request"]})  # 날짜가 없는 요청은 오늘·지금 (주 시연 문장)
            done.append(r["id"])
        except Exception as e:  # noqa: BLE001
            skipped.append(f"{r.get('id')}: {type(e).__name__}")
    return {"done": done, "skipped": skipped}


def tick(now: datetime, plan: Callable[[dict], Any] | None = None) -> dict[str, Any]:
    """한 번 깨어났을 때 할 일 (테스트에서 시각을 넣어 부른다)."""
    status = load_status()
    days = _int("BOOKEXP_REFRESH_DAYS", 7)
    last = status.get("last_refresh")
    due = days > 0 and (last is None or now - datetime.fromisoformat(last) >= timedelta(days=days))
    if due:
        res = refresh_hours(now)
        status["last_refresh"] = now.isoformat(timespec="minutes")
        status["refresh"] = res
        _log(f"자료실 시간 {res.get('hours')}, 홈페이지 점검 {res.get('homepage_check')}")
    from .d4l import daily_hard_limit

    if (plan is not None and daily_hard_limit() >= _int("BOOKEXP_PREWARM_MIN_LIMIT", 1000)
            and now.hour >= 6 and status.get("prewarm_date") != now.date().isoformat()):
        status["prewarm_date"] = now.date().isoformat()
        status["prewarm"] = prewarm(plan)
        _log(f"아침 미리 채우기 {status['prewarm']}")
    save_status(status)
    return status


def start(plan: Callable[[dict], Any] | None = None) -> threading.Thread | None:
    """서버(--http)에서 한 번 부른다. 백그라운드 스레드가 한 시간마다 깨어나 tick을 돈다."""
    global _thread
    if _int("BOOKEXP_REFRESH_DAYS", 7) <= 0 or (_thread is not None and _thread.is_alive()):
        return _thread
    delay = _int("BOOKEXP_REFRESH_DELAY_S", 300)

    def loop() -> None:
        time.sleep(delay)
        while True:
            try:
                tick(datetime.now(KST), plan)
            except Exception as e:  # noqa: BLE001 — 갱신 스레드가 죽어도 서비스는 계속
                _log(f"오류 {type(e).__name__}: {e}")
            time.sleep(3600)

    _thread = threading.Thread(target=loop, name="bookexp-refresh", daemon=True)
    _thread.start()
    _log(f"주간 갱신 시작 ({delay}초 뒤 첫 확인, 이후 한 시간마다 확인)")
    return _thread
