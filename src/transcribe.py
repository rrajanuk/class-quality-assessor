"""Stage 2: local speech-to-text with timestamps (faster-whisper, CPU, int8).

Model choice, measured on a 5-minute slice on an 8-thread laptop CPU: "base" with
batched decoding and 4 threads ran at ~14x realtime; "small" was 3x slower with no
gain in agreement with the platform transcript. More threads than physical cores
made it slower.

Run from the repo root:  python -m src.transcribe <path> [model]
The language is detected by voting over several windows, not assumed.
Cached as work/cache/<file key>/transcript_<model>.json.
"""
from __future__ import annotations

import json
import os
import sys
import time
import wave
from collections import Counter
from pathlib import Path

import numpy as np

from src.common import cache_dir
from src.extract import extract_audio

DEFAULT_MODEL = os.environ.get("WHISPER_MODEL", "base")
_models: dict = {}


def load_model(name: str):
    if name not in _models:
        from faster_whisper import BatchedInferencePipeline, WhisperModel
        # Four threads was fastest on the 8-thread build machine; never more than the host has.
        threads = int(os.environ.get("WHISPER_THREADS", max(1, min(4, os.cpu_count() or 4))))
        model = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=threads)
        _models[name] = (model, BatchedInferencePipeline(model))
    return _models[name]


def read_wav(path: Path, start: float = 0.0, seconds: float | None = None) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        sr = w.getframerate()
        w.setpos(min(int(start * sr), w.getnframes()))
        n = w.getnframes() - w.tell() if seconds is None else int(seconds * sr)
        pcm = np.frombuffer(w.readframes(n), dtype=np.int16)
    return pcm.astype(np.float32) / 32768.0


def detect_language(model, audio: np.ndarray, sr: int = 16000, windows: int = 5) -> dict:
    """Vote over evenly spaced 30 s windows; the opening alone is often silence."""
    votes: Counter = Counter()
    total = len(audio) / sr
    for i in range(windows):
        start = total * (i + 0.5) / windows
        chunk = audio[int(start * sr): int((start + 30) * sr)]
        if len(chunk) < sr * 5:
            continue
        lang, prob, _ = model.detect_language(chunk)
        votes[lang] += prob
    if not votes:
        return {"language": "en", "share": 0.0, "votes": {}}
    lang, score = votes.most_common(1)[0]
    return {"language": lang, "share": round(score / sum(votes.values()), 3),
            "votes": {k: round(v, 2) for k, v in votes.items()}}


def transcribe_audio(audio: np.ndarray, model_name: str = DEFAULT_MODEL, language: str | None = None,
                     on_progress=None) -> dict:
    """on_progress(fraction of the audio transcribed so far) is called as segments arrive."""
    t_load = time.time()
    model, batched = load_model(model_name)  # loaded once per process, then reused
    t0 = time.time()
    det = detect_language(model, audio) if language is None else {"language": language, "share": 1.0, "votes": {}}
    # Batched decoding with the voice-activity filter on: silence is skipped, not decoded,
    # and no chunk conditions on earlier text, so one bad segment cannot poison the rest.
    # without_timestamps=False matters: the batched default returns one ~30 s segment
    # per chunk, which is useless for timestamped evidence.
    segments, info = batched.transcribe(audio, language=det["language"], beam_size=1, batch_size=8,
                                        vad_filter=True, without_timestamps=False)
    total = max(len(audio) / 16000, 1.0)
    segs = []
    for s in segments:
        segs.append({"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(),
                     "avg_logprob": round(s.avg_logprob, 3), "no_speech_prob": round(s.no_speech_prob, 3)})
        if on_progress:
            on_progress(min(1.0, s.end / total))
    return {"model": model_name, "language": det["language"], "language_share": det["share"],
            "language_votes": det["votes"], "duration": round(len(audio) / 16000, 1),
            "speech_duration": round(info.duration_after_vad, 1),
            "elapsed": round(time.time() - t0, 1), "model_load_s": round(t0 - t_load, 1), "segments": segs}


def transcript_path(video: Path, model_name: str = DEFAULT_MODEL, work_dir: Path | str | None = None) -> Path:
    return cache_dir(video, work_dir) / f"transcript_{model_name}_v2.json"


def transcribe(video: Path, model_name: str = DEFAULT_MODEL, work_dir: Path | str | None = None,
               on_progress=None) -> dict:
    video = Path(video)
    out = transcript_path(video, model_name, work_dir)
    if out.exists():
        return json.loads(out.read_text(encoding="utf-8"))
    result = transcribe_audio(read_wav(extract_audio(video, cache_dir(video, work_dir))), model_name,
                              on_progress=on_progress)
    out.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


if __name__ == "__main__":
    r = transcribe(Path(sys.argv[1]), *(sys.argv[2:3]))
    print(f"{r['language']} ({r['language_share']}), {len(r['segments'])} segments, {r['elapsed']}s")
