"""Check audio-only speaker separation against the speaker labels in the platform transcripts.

Run from the repo root:  python -m scripts.eval_speakers [pitch_weight] [child_threshold]
The platform transcript is the reference only; the pipeline never reads it.
"""
from __future__ import annotations

import sys

import numpy as np

from src.common import cache_dir, find_recordings
from src.features import audio_track, tutor_of
from src.speakers import separate
from src.transcribe import read_wav
from src.vtt import parse_vtt


def main() -> None:
    pw = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
    th = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0
    print(f"{'id':<17} {'folder':<13} win_acc  child_share ref/est  children ref(active)/est  sep   gap_st  reliab    top2 ref/est")
    errs = []
    for rec in find_recordings():
        vtt = parse_vtt(rec.transcript)
        tutor = tutor_of(vtt)
        sp = separate(read_wav(cache_dir(rec.path) / "audio16k.wav"), audio_track(cache_dir(rec.path)), pw, th)
        starts = np.array([s["start"] for s in vtt])
        ends = np.array([s["end"] for s in vtt])
        ref_child = np.array([s["speaker"] != tutor for s in vtt])
        ok = n = 0
        for a, b, child in sp["windows"]:
            mid = (a + b) / 2
            hit = np.flatnonzero((starts <= mid) & (mid <= ends))
            if len(hit):
                n += 1
                ok += bool(ref_child[hit[0]]) == child
        ref_share = float((ends - starts)[ref_child].sum() / (ends - starts).sum())
        turns: dict[str, int] = {}
        for s in vtt:
            if s["speaker"] != tutor:
                turns[s["speaker"]] = turns.get(s["speaker"], 0) + 1
        active = sum(v >= 3 for v in turns.values())
        c = sorted(turns.values(), reverse=True)
        e = sorted((d["turns"] for d in sp["turn_distribution"]), reverse=True)
        errs.append(abs(ref_share - sp["talk_share"]))
        print(f"{rec.rid:<17} {rec.folder:<13} {ok / max(1, n):6.0%}   {ref_share:5.0%} / {sp['talk_share']:5.0%}        "
              f"{len(turns):2d}({active:2d}) / {sp['distinct_speakers']:2d}            {sp['separation']:4.2f}  "
              f"{sp['pitch_gap_semitones']:5.1f}  {sp['reliability']:<8}  {sum(c[:2]) / max(1, sum(c)):4.0%} / {sum(e[:2]) / max(1, sum(e)):4.0%}")
    print(f"mean abs error of child talk share: {np.mean(errs):.1%}")


if __name__ == "__main__":
    main()
