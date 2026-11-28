"""Time speech-to-text on a 5-minute slice to pick a model size.

Run from the repo root:  python -m scripts.time_stt [recording id] [models...]
Prints speed and a rough agreement score against the platform .vtt, no text.
"""
from __future__ import annotations

import re
import sys
import time

from src.common import find_recordings
from src.extract import extract_audio
from src.transcribe import load_model, read_wav, transcribe_audio

START, LENGTH = 600.0, 300.0


def vtt_words(path, start: float, end: float) -> list[str]:
    words: list[str] = []
    blocks = re.split(r"\n\s*\n", path.read_text(encoding="utf-8"))
    for b in blocks:
        m = re.search(r"(\d+):(\d+):([\d.]+) -->", b)
        if not m:
            continue
        t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        if start <= t < end:
            text = b.split("-->", 1)[1].split("\n", 1)[1] if "\n" in b.split("-->", 1)[1] else ""
            text = text.split(":", 1)[1] if ":" in text else text  # drop speaker label
            words += re.findall(r"[a-z']+", text.lower())
    return words


def main() -> None:
    rid = sys.argv[1] if len(sys.argv) > 1 else "B516_2026-09-03"
    models = sys.argv[2:] or ["base", "small"]
    rec = next(r for r in find_recordings() if r.rid == rid)
    audio = read_wav(extract_audio(rec.path), START, LENGTH)
    ref = vtt_words(rec.transcript, START, START + LENGTH) if rec.transcript else []
    for name in models:
        t0 = time.time()
        load_model(name)
        load_s = time.time() - t0
        r = transcribe_audio(audio, name)
        hyp = re.findall(r"[a-z']+", " ".join(s["text"] for s in r["segments"]).lower())
        overlap = len(set(hyp) & set(ref)) / max(1, len(set(ref)))
        print(f"{name:<7} load {load_s:5.1f}s  run {r['elapsed']:6.1f}s  = {LENGTH / r['elapsed']:4.1f}x realtime  "
              f"lang {r['language']} {r['language_votes']}  words {len(hyp)} (vtt {len(ref)})  "
              f"vocab overlap with vtt {overlap:.0%}", flush=True)


if __name__ == "__main__":
    main()
