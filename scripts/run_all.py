"""Run one pipeline stage over every recording under data/.

Run from the repo root:  python -m scripts.run_all extract|transcribe|features
"""
from __future__ import annotations

import sys
import time

from src.common import find_recordings


def main() -> None:
    stage = sys.argv[1] if len(sys.argv) > 1 else "extract"
    extra = sys.argv[2:]
    for rec in find_recordings():
        t0 = time.time()
        if stage == "extract":
            from src.extract import extract_audio, extract_frames
            extract_audio(rec.path)
            extract_frames(rec.path)
        elif stage == "transcribe":
            from src.transcribe import transcribe
            transcribe(rec.path, *extra)
        elif stage == "features":
            from src.common import WORK_DIR
            from src.features import compute_features
            compute_features(str(rec.path), str(WORK_DIR))
        else:
            raise SystemExit(f"unknown stage {stage}")
        print(f"{stage:<10} {rec.rid:<17} {time.time() - t0:6.1f}s", flush=True)


if __name__ == "__main__":
    main()
