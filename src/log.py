"""Server-side log of failed runs, to stdout so `docker logs` shows it.

Only code locations and the exception type are written. The exception's own message is
left out (it can quote transcript text or a name); for a file error the path is kept,
which is always one of our own generated paths.
"""
from __future__ import annotations

import sys
import time
import traceback


def log_failure(where: str, exc: BaseException) -> None:
    frames = traceback.extract_tb(exc.__traceback__)
    lines = [f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] FAILED in {where}: {type(exc).__name__}"]
    if isinstance(exc, OSError):
        lines.append(f"  os error: {exc.strerror or ''} | path: {exc.filename or ''}")
    lines += [f"  at {f.filename}:{f.lineno} in {f.name}: {f.line or ''}" for f in frames]
    print("\n".join(lines), file=sys.stdout, flush=True)
