"""Stage 1: pull 16 kHz mono audio and sparsely sampled frames out of a recording.

Run from the repo root:  python -m src.extract <path> [--every 10]
Outputs are cached under work/cache/<file key>/ and reused on later runs.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

import av
import cv2
import imageio_ffmpeg

from src.common import cache_dir

FRAME_WIDTH = 1280


def extract_audio(video: Path, out_dir: Path | None = None) -> Path:
    """Decode the audio track to 16 kHz mono 16-bit WAV."""
    wav = (out_dir or cache_dir(video)) / "audio16k.wav"
    if wav.exists() and wav.stat().st_size > 1000:
        return wav
    tmp = wav.with_suffix(".part.wav")
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(video),
           "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(tmp)]
    subprocess.run(cmd, check=True)
    tmp.replace(wav)
    return wav


def extract_frames(video: Path, every: float = 10.0, out_dir: Path | None = None) -> Path:
    """Save roughly one frame per `every` seconds; returns the index JSON path.

    Seeks to the keyframe at or before each target time and keeps that keyframe,
    so nothing between samples is decoded. The index records the real timestamp.
    """
    base = out_dir or cache_dir(video)
    fdir = base / f"frames_{int(every)}s"
    index = fdir / "index.json"
    if index.exists():
        return index
    fdir.mkdir(parents=True, exist_ok=True)
    entries: list[dict] = []
    with av.open(str(video)) as c:
        stream = c.streams.video[0]
        stream.thread_type = "AUTO"
        duration = (c.duration or 0) / av.time_base
        height = int(round(FRAME_WIDTH * stream.height / stream.width / 2) * 2)
        last_t = -1.0
        t = 0.0
        while t < duration:
            c.seek(int(t * av.time_base), backward=True, any_frame=False)
            frame = next(c.decode(stream), None)
            if frame is not None and frame.time is not None and frame.time > last_t + 1e-3:
                name = f"{len(entries):05d}.jpg"
                img = frame.to_ndarray(width=FRAME_WIDTH, height=height, format="bgr24")
                ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
                (fdir / name).write_bytes(buf.tobytes())  # imwrite cannot handle non-ASCII paths
                entries.append({"t": round(frame.time, 2), "file": name})
                last_t = frame.time
            t += every
    index.write_text(json.dumps({"every": every, "duration": duration, "frames": entries}))
    return index


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--every", type=float, default=10.0)
    a = ap.parse_args()
    t0 = time.time()
    wav = extract_audio(a.path)
    t1 = time.time()
    idx = extract_frames(a.path, a.every)
    n = len(json.loads(idx.read_text())["frames"])
    print(f"audio {wav.stat().st_size / 1e6:.0f} MB in {t1 - t0:.1f}s; {n} frames in {time.time() - t1:.1f}s")


if __name__ == "__main__":
    main()
