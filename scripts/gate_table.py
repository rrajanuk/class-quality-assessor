"""Print the four compliance gates for every sample: pass or fail, with the evidence line.

Run from the repo root:  python -m scripts.gate_table
Uses cached frames and audio only, so it does not wait for transcription.
"""
from __future__ import annotations

from src.common import cache_dir, find_recordings
from src.features import audio_track, summarise_audio, summarise_visual, visual_features
from src.rubric import _gates


def main() -> None:
    for r in find_recordings():
        c = cache_dir(r.path)
        gates, cap = _gates({"visual": summarise_visual(visual_features(c)), "audio": summarise_audio(audio_track(c))})
        marks = " ".join(f"{g['name'].split()[0]}:{'PASS' if g['passed'] else 'FAIL'}" for g in gates)
        print(f"{r.rid:<17} {r.folder:<13} {marks}  cap {cap}")
        for g in gates:
            if not g["passed"]:
                print(f"    {g['name']}: {g['evidence']}")


if __name__ == "__main__":
    main()
