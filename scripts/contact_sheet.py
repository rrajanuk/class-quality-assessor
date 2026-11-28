"""Build a contact sheet of speaker views for a person to look at locally.

Run from the repo root:  python -m scripts.contact_sheet
Writes work/contact_sheet.jpg (never committed). One row per recording: six
frames where a face was found, then two where the speaker tile was dark with no
face. The script picks frames from numbers alone; nobody views them in the build.
"""
from __future__ import annotations

import json

import cv2
import numpy as np

from src.common import WORK_DIR, cache_dir, find_recordings, hms
from src.extract import FRAMES_DIR
from src.features import TILE, visual_features

W, H = 320, 180


def _thumb(fdir, name: str, mode: str) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer((fdir / name).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if mode != "full":
        x0, y0, x1, y1 = TILE
        img = img[y0:y1, x0:x1]
    return cv2.resize(img, (W, H), interpolation=cv2.INTER_CUBIC)


def _pick(rows: list[tuple[dict, str]], k: int) -> list[tuple[dict, str]]:
    if len(rows) <= k:
        return rows
    return [rows[int(i)] for i in np.linspace(0, len(rows) - 1, k)]


def main() -> None:
    strips = []
    for n, rec in enumerate(find_recordings()):
        cdir = cache_dir(rec.path)
        fdir = cdir / FRAMES_DIR
        files = [f["file"] for f in json.loads((fdir / "index.json").read_text())["frames"]]
        rows = list(zip(visual_features(cdir)["rows"], files))
        faces = _pick([r for r in rows if r[0]["mode"] != "none"], 6)
        dark = _pick([r for r in rows if r[0]["mode"] == "none" and r[0]["tile_dark"]], 2)
        cells = []
        for r, name in faces + dark:
            t = _thumb(fdir, name, r["mode"])
            tag = {"tile": "corner tile", "full": "full screen", "none": "NO FACE, dark tile"}[r["mode"]]
            cv2.rectangle(t, (0, H - 20), (W, H), (0, 0, 0), -1)
            cv2.putText(t, f"{hms(r['t'])} {tag}", (4, H - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
            cells.append(t)
        cells += [np.zeros((H, W, 3), np.uint8)] * (8 - len(cells))
        label = np.full((H, 230, 3), 255, np.uint8)
        cv2.putText(label, f"Row {chr(65 + n)}", (8, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
        cv2.putText(label, rec.rid, (8, 90), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 1)
        cv2.putText(label, rec.folder, (8, 120), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 1)
        strips.append(np.hstack([label] + cells))
    out = WORK_DIR / "contact_sheet.jpg"
    ok, buf = cv2.imencode(".jpg", np.vstack(strips), [cv2.IMWRITE_JPEG_QUALITY, 88])
    out.write_bytes(buf.tobytes())
    print(out)


if __name__ == "__main__":
    main()
