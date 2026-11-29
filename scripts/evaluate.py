"""Run every sample through features + rubric and print predicted versus labelled grade.

Run from the repo root:
    python -m scripts.evaluate            rules only
    python -m scripts.evaluate --llm      rules only, then rules + AI judgements
    python -m scripts.evaluate --vtt      rules only, then the same with each sample's platform transcript used for speaker labels

--llm sends redacted excerpts through src.explain.review (one small paid call per
sample; needs LLM_API_KEY) and caches the returned judgements in work/, so a rerun
after a rubric change costs nothing. --fresh ignores that cache. --done-only skips
recordings whose transcript is not cached yet.
"""
from __future__ import annotations

import json
import os
import sys

from src.common import WORK_DIR, cache_dir, find_recordings
from src.features import compute_features
from src.rubric import GRADES, SOFT, apply_judgements, score
from src.transcribe import DEFAULT_MODEL, transcribe, transcript_path

HEAD = (f"{'id':<17} {'folder':<13} {'label':<9} {'predicted':<9} {'':<3} share  "
        "tutor /35 [intro newj quest tone concl hw activ]  children /20 [share turns balance sustain]")


def _row(rec, r: dict) -> tuple[str, int | None]:
    d = GRADES.index(r["grade"]) - GRADES.index(rec.label) if rec.label else None
    diff = "" if d is None else "ok" if d == 0 else f"{d:+d}"
    crit = " ".join(f"{c['score']}{'*' if c.get('source') == 'ai' else ''}" for c in r["tutor"]["criteria"])
    kids = " ".join(str(c["score"]) for c in r["children"]["criteria"])
    gates = "".join({"pass": "Y", "fail": "N", "not_judged": "-", "warning": "w"}[g["status"]] for g in r["gates"])
    return (f"{rec.rid:<17} {rec.folder:<13} {rec.label or '-':<9} {r['grade']:<9} {diff:<3} "
            f"{r['meta']['score_share']:.2f}  T {r['tutor']['score']:2d} [{crit}]  "
            f"C {r['children']['score']:2d} [{kids}] {r['children']['reliability']:<8} gates {gates} "
            f"before gates {r['meta']['grade_before_gates']:<9} {r['confidence']}"), d


def _table(title: str, pairs: list) -> None:
    rows = [_row(rec, r) for rec, r in pairs]
    diffs = [d for _, d in rows if d is not None]
    print(f"\n{title}\n{HEAD}")
    print("\n".join(line for line, _ in rows))
    if diffs:
        print(f"exact {sum(d == 0 for d in diffs)}/{len(diffs)}, within one grade "
              f"{sum(abs(d) <= 1 for d in diffs)}/{len(diffs)}, worst miss {max(diffs, key=abs):+d}")


TOKENS = {"calls": 0, "input_tokens": 0, "output_tokens": 0}  # last attempt of each fresh call


def _judgements(rec, result: dict, key: str, fresh: bool) -> dict | None:
    """AI judgements for one sample, from the cache in work/ or one call to review()."""
    from src.explain import LAST_USAGE, LLMUnavailable, review
    path = cache_dir(rec.path) / "judgements.json"
    if path.exists() and not fresh:
        return json.loads(path.read_text())
    try:
        out = review(result, transcribe(rec.path)["segments"], key)
    except LLMUnavailable as e:
        print(f"  {rec.rid}: no AI review ({e})")
        return None
    path.write_text(json.dumps(out["judgements"]))
    TOKENS["calls"] += 1
    for k in ("input_tokens", "output_tokens"):
        TOKENS[k] += LAST_USAGE.get(k, 0)
    print(f"  {rec.rid}: {out['excerpts_sent']} excerpts sent, tokens {dict(LAST_USAGE)}")
    return out["judgements"]


def main() -> None:
    done_only, llm, fresh = (f in sys.argv for f in ("--done-only", "--llm", "--fresh"))
    with_vtt = "--vtt" in sys.argv
    recs = [r for r in find_recordings()
            if not done_only or transcript_path(r.path, DEFAULT_MODEL, None).exists()]
    rules = [(rec, score(compute_features(str(rec.path), str(WORK_DIR)))) for rec in recs]
    _table("RULES ONLY", rules)
    if with_vtt:
        pairs = [(rec, score(compute_features(str(rec.path), str(WORK_DIR), vtt_path=str(rec.transcript))))
                 for rec in recs if rec.transcript]
        _table("RULES ONLY, WITH THE PLATFORM TRANSCRIPT (.vtt) used for speaker labels only", pairs)
        before = {rec.rid: r for rec, r in rules}
        changed = [f"{rec.rid} {before[rec.rid]['grade']} -> {r['grade']}" for rec, r in pairs
                   if r["grade"] != before[rec.rid]["grade"]]
        print("grades that change with the platform transcript: " + (", ".join(changed) or "none"))
        print("children who spoke (speech-to-text estimate -> platform labels): " + ", ".join(
            f"{rec.rid} {before[rec.rid]['children']['distinct_speakers']}->{r['children']['distinct_speakers']}"
            for rec, r in pairs))
    if not llm:
        return
    from src.env import load_env
    load_env()
    key = os.environ.get("LLM_API_KEY", "")
    if not key:
        print("\nLLM_API_KEY is not set; skipping the AI mode.")
        return
    both = []
    for rec, r in rules:
        j = _judgements(rec, r, key, fresh)
        both.append((rec, apply_judgements(r, j, affects_grade=True) if j else r))
        if j:
            print(f"  {rec.rid}: " + ", ".join(f"{k} {j[k]['score']}" if k in j else f"{k} -" for k in SOFT))
    _table("RULES + AI JUDGEMENTS, the experiment (AI_AFFECTS_GRADE=true; * = scored by the AI review)", both)
    print("The app's default grade is the RULES ONLY table; the AI scores are shown as a second opinion.")
    from src.explain import PARSE_LOG
    print(f"fresh AI reviews {TOKENS['calls']}, unusable replies (retried) {len(PARSE_LOG)}, "
          f"tokens in {TOKENS['input_tokens']}, out {TOKENS['output_tokens']} (a retried call counts its last attempt only)")


if __name__ == "__main__":
    main()
