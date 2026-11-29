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
FRAMES_DIR = "frames_fixed"   # frames at fixed timestamps; the same file always gives the same frames
SHORT_CLIP_S = 600            # clips shorter than this are sampled twice as often
FFMPEG_TIMEOUT_S = 900        # decoding the sound of a long class takes a minute or two; never this long
LOCAL_ONLY = "file"           # the recording is one local file: the decoder may open nothing else


def extract_audio(video: Path, out_dir: Path | None = None) -> Path:
    """Decode the audio track to 16 kHz mono 16-bit WAV."""
    wav = (out_dir or cache_dir(video)) / "audio16k.wav"
    if wav.exists() and wav.stat().st_size > 1000:
        return wav
    tmp = wav.with_suffix(".part.wav")
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-nostdin", "-loglevel", "error", "-protocol_whitelist", LOCAL_ONLY,
           "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(tmp)]
    subprocess.run(cmd, check=True, timeout=FFMPEG_TIMEOUT_S, stdin=subprocess.DEVNULL)
    tmp.replace(wav)
    return wav


def extract_frames(video: Path, every: float | None = None, out_dir: Path | None = None) -> Path:
    """Save one frame at each fixed timestamp (every/2, then every `every` seconds).

    Default spacing is 20 s, or 10 s for clips under ten minutes. For each timestamp
    it seeks to the keyframe before it and decodes forward to the first frame at or
    after it, so the result does not depend on where the encoder put its keyframes.
    Returns the index JSON path; the index records each frame's real timestamp.
    """
    base = out_dir or cache_dir(video)
    fdir = base / FRAMES_DIR
    index = fdir / "index.json"
    if index.exists():
        return index
    fdir.mkdir(parents=True, exist_ok=True)
    entries: list[dict] = []
    with av.open(str(video), options={"protocol_whitelist": LOCAL_ONLY}) as c:
        stream = c.streams.video[0]
        stream.thread_type = "AUTO"
        duration = (c.duration or 0) / av.time_base
        if every is None:
            every = 10.0 if duration < SHORT_CLIP_S else 20.0
        height = int(round(FRAME_WIDTH * stream.height / stream.width / 2) * 2)
        t = every / 2
        while t < duration:
            c.seek(int(t * av.time_base), backward=True, any_frame=False)
            frame = next((f for f in c.decode(stream) if f.time is not None and f.time >= t - 0.02), None)
            if frame is None:  # past the last video frame
                break
            name = f"{len(entries):05d}.jpg"
            img = frame.to_ndarray(width=FRAME_WIDTH, height=height, format="bgr24")
            ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
            (fdir / name).write_bytes(buf.tobytes())  # imwrite cannot handle non-ASCII paths
            entries.append({"t": round(t, 2), "file": name})
            t += every
    index.write_text(json.dumps({"every": every, "duration": duration, "frames": entries}))
    return index


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--every", type=float, default=None)
    a = ap.parse_args()
    t0 = time.time()
    wav = extract_audio(a.path)
    t1 = time.time()
    idx = extract_frames(a.path, a.every)
    n = len(json.loads(idx.read_text())["frames"])
    print(f"audio {wav.stat().st_size / 1e6:.0f} MB in {t1 - t0:.1f}s; {n} frames in {time.time() - t1:.1f}s")


if __name__ == "__main__":
    main()
