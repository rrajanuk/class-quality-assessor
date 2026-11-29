"""Global demo quota: a fixed number of AI-assisted assessments on our own key.

One counter for the whole app (no logins), kept in work/usage.json. Streamlit
sessions are threads of one process, so a lock makes reserve/release atomic.
The counter resets if the host wipes work/ on redeploy; the provider's hard
spend limit is the real backstop.
"""
from __future__ import annotations

import json
import os
import threading

from src.common import WORK_DIR

LIMIT = int(os.environ.get("DEMO_AI_LIMIT", "10"))
LIMIT_MESSAGE = "The free trial limit for this demo has been reached. Add your own API key to continue."
_PATH = WORK_DIR / "usage.json"
_LOCK = threading.Lock()


def _read() -> int:
    try:
        return int(json.loads(_PATH.read_text(encoding="utf-8"))["used"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def _write(n: int) -> None:
    _PATH.parent.mkdir(parents=True, exist_ok=True)
    _PATH.write_text(json.dumps({"used": n}), encoding="utf-8")


def used() -> int:
    with _LOCK:
        return _read()


def remaining() -> int:
    return max(0, LIMIT - used())


def try_reserve() -> bool:
    """Claim one assessment before calling the LLM. False when the quota is used up."""
    with _LOCK:
        n = _read()
        if n >= LIMIT:
            return False
        _write(n + 1)
        return True


def release() -> None:
    """Give the claim back when the LLM call failed, so only successful runs count."""
    with _LOCK:
        _write(max(0, _read() - 1))
