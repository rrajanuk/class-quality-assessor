"""Study colour and contrast statistics of the speaker view, to design the backdrop detector.

Run from the repo root:  python -m scripts.backdrop_study
Prints numbers only. For each recording: quartiles of each statistic over the
upper part of the corner tile and of the full frame.
"""
from __future__ import annotations

import json

import cv2
import numpy as np

from src.common import WORK_DIR, cache_dir, find_recordings
from src.extract import FRAMES_DIR
from src.features import TILE


def stats(region: np.ndarray) -> list[float]:
    """dark, white, coloured, mid-grey shares of the upper 55% of a region, plus edge density."""
    top = region[: int(region.shape[0] * 0.55)]
    hsv = cv2.cvtColor(top, cv2.COLOR_BGR2HSV)
    s, v = hsv[:, :, 1].astype(int), hsv[:, :, 2].astype(int)
    dark = (v < 60).mean()
    white = ((v > 170) & (s < 50)).mean()
    colour = ((s > 90) & (v > 60)).mean()
    mid = 1 - dark - white - colour
    edges = (cv2.Canny(cv2.cvtColor(top, cv2.COLOR_BGR2GRAY), 80, 160) > 0).mean()
    return [float(dark), float(white), float(colour), float(mid), float(edges)]


def main() -> None:
    out = {}
    for rec in find_recordings():
        cdir = cache_dir(rec.path)
        fdir = cdir / FRAMES_DIR
        rows = []
        for f in json.loads((fdir / "index.json").read_text())["frames"]:
            img = cv2.imdecode(np.frombuffer((fdir / f["file"]).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
            x0, y0, x1, y1 = TILE
            rows.append([f["t"]] + stats(img[y0:y1, x0:x1]) + stats(img))
        a = np.array(rows)
        out[rec.rid] = a.tolist()
        print(f"\n{rec.rid} {rec.folder} frames {len(a)}")
        for name, off in (("tile", 1), ("full", 6)):
            q = np.percentile(a[:, off:off + 5], [10, 50, 90], axis=0).round(2)
            print(f"  {name} dark/white/colour/mid/edges p10 {q[0].tolist()} p50 {q[1].tolist()} p90 {q[2].tolist()}")
            for dmin, wlo, cmax in ((0.45, 0.03, 0.05), (0.55, 0.04, 0.03), (0.35, 0.02, 0.08)):
                d, w, c = a[:, off], a[:, off + 1], a[:, off + 2]
                hit = (d >= dmin) & (w >= wlo) & (w <= 0.45) & (c <= cmax)
                print(f"    rule dark>={dmin} white>={wlo} colour<={cmax}: {hit.mean():.0%}", end="")
            print()
    (WORK_DIR / "backdrop_stats.json").write_text(json.dumps(out))


if __name__ == "__main__":
    main()
