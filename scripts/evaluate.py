"""Run every sample through features + rubric and print predicted versus labelled grade.

Run from the repo root:  python -m scripts.evaluate [--done-only]
--done-only skips recordings whose transcript is not cached yet.
"""
from __future__ import annotations

import sys

from src.common import WORK_DIR, find_recordings
from src.features import compute_features
from src.rubric import GRADES, score
from src.transcribe import DEFAULT_MODEL, transcript_path


def main() -> None:
    done_only = "--done-only" in sys.argv
    rows, exact, near, n = [], 0, 0, 0
    for rec in find_recordings():
        if done_only and not transcript_path(rec.path, DEFAULT_MODEL, None).exists():
            continue
        r = score(compute_features(str(rec.path), str(WORK_DIR)))
        diff = ""
        if rec.label:
            d = GRADES.index(r["grade"]) - GRADES.index(rec.label)
            n += 1
            exact += d == 0
            near += abs(d) <= 1
            diff = "ok" if d == 0 else f"{d:+d}"
        crit = " ".join(str(c["score"]) for c in r["tutor"]["criteria"])
        kids = " ".join(str(c["score"]) for c in r["children"]["criteria"])
        gates = "".join("Y" if g["passed"] else "N" for g in r["gates"])
        rows.append(f"{rec.rid:<17} {rec.folder:<13} {rec.label or '-':<9} {r['grade']:<9} {diff:<3} "
                    f"{r['meta']['score_share']:.2f}  T {r['tutor']['score']:2d} [{crit}]  "
                    f"C {r['children']['score']:2d} [{kids}] {r['children']['reliability']:<8} gates {gates} {r['confidence']}")
    print(f"{'id':<17} {'folder':<13} {'label':<9} {'predicted':<9} {'':<3} share  tutor /30 [intro newj quest tone concl activ]  "
          "children /20 [share turns balance sustain]")
    print("\n".join(rows))
    if n:
        print(f"\nexact {exact}/{n}, within one grade {near}/{n}")


if __name__ == "__main__":
    main()
