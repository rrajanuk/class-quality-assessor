"""Inventory every recording under data/: container, video and audio properties.

Run from the repo root:  python -m scripts.inventory
Writes work/inventory.csv and prints a table. Reads metadata only.
"""
from __future__ import annotations

import csv

import av

from src.common import WORK_DIR, Recording, find_recordings, hms


def probe(rec: Recording) -> dict:
    row: dict = {
        "id": rec.rid,
        "folder": rec.folder,
        "label": rec.label or "-",
        "batch": rec.batch or "-",
        "size_mb": round(rec.path.stat().st_size / 1e6, 1),
        "has_vtt": "yes" if rec.transcript else "no",
    }
    try:
        with av.open(str(rec.path)) as c:
            dur = (c.duration or 0) / av.time_base
            row["duration"] = hms(dur)
            row["duration_s"] = round(dur, 1)
            v = c.streams.video[0] if c.streams.video else None
            a = c.streams.audio[0] if c.streams.audio else None
            if v is not None:
                row["resolution"] = f"{v.width}x{v.height}"
                row["fps"] = round(float(v.average_rate), 2) if v.average_rate else ""
                row["vcodec"] = v.codec_context.name
                vdur = float(v.duration * v.time_base) if v.duration else 0.0
            else:
                row["resolution"], row["fps"], row["vcodec"], vdur = "none", "", "", 0.0
            if a is not None:
                row["audio_ch"] = a.codec_context.channels
                row["audio_hz"] = a.codec_context.sample_rate
                row["acodec"] = a.codec_context.name
                adur = float(a.duration * a.time_base) if a.duration else 0.0
            else:
                row["audio_ch"], row["audio_hz"], row["acodec"], adur = 0, 0, "", 0.0
            row["kbps"] = round(rec.path.stat().st_size * 8 / 1000 / dur) if dur else 0
            notes = []
            if v is None:
                notes.append("no video stream")
            if a is None:
                notes.append("no audio stream")
            if vdur and adur and abs(vdur - adur) > 5:
                notes.append(f"audio/video length differ by {abs(vdur - adur):.0f}s")
            if len(c.streams.video) > 1 or len(c.streams.audio) > 1:
                notes.append("multiple streams")
            if dur < 600:
                notes.append("under 10 min")
            row["notes"] = "; ".join(notes)
    except Exception as e:  # corrupt or unreadable file
        row["notes"] = f"UNREADABLE: {type(e).__name__}: {e}"
    return row


def main() -> None:
    rows = [probe(r) for r in find_recordings()]
    cols = ["id", "folder", "label", "batch", "size_mb", "duration", "duration_s", "resolution",
            "fps", "vcodec", "kbps", "audio_ch", "audio_hz", "acodec", "has_vtt", "notes"]
    WORK_DIR.mkdir(exist_ok=True)
    with (WORK_DIR / "inventory.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    widths = {c: max(len(c), *(len(str(r.get(c, ""))) for r in rows)) for c in cols}
    print("  ".join(c.ljust(widths[c]) for c in cols))
    for r in rows:
        print("  ".join(str(r.get(c, "")).ljust(widths[c]) for c in cols))
    total = sum(r.get("duration_s", 0) for r in rows)
    print(f"\n{len(rows)} recordings, total {hms(total)}, {sum(r['size_mb'] for r in rows) / 1000:.2f} GB")


if __name__ == "__main__":
    main()
