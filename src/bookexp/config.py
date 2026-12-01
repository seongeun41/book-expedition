"""경로와 환경 변수. `.env` 값은 절대 출력하지 않는다 (출력 전에 `mask()`)."""
from __future__ import annotations

import os
import pathlib
from functools import lru_cache

ROOT = pathlib.Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
PROCESSED = DATA / "processed"
CACHE = PROCESSED / "cache"
FIXTURES = ROOT / "tests" / "fixtures"


@lru_cache(maxsize=1)
def load_env() -> dict[str, str]:
    """`.env`를 읽는다. 같은 이름의 OS 환경 변수가 있으면 그것이 우선한다."""
    env: dict[str, str] = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    for k in list(env):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


def get_setting(name: str, default: str = "") -> str:
    return os.environ.get(name) or load_env().get(name) or default


def secrets() -> list[str]:
    return [v for k, v in load_env().items() if v and ("KEY" in k or "TOKEN" in k or "SECRET" in k)]


def mask(text: str, extra: list[str] | None = None) -> str:
    for s in [*(extra or []), *secrets()]:
        if s:
            text = text.replace(s, "***")
    return text
