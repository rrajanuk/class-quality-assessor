"""End to end: ingest -> local stages (session A) -> optional AI review -> result.

    python -m src.pipeline <video> [transcript.vtt] [--llm]

Local stages come from session A: features.compute_features(video_path, work_dir,
progress) then rubric.score(features). The optional AI layer runs last.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Callable

from src import usage
from src.common import WORK_DIR
from src.explain import LLMUnavailable, review
from src.log import mask_secrets

# (key, label) in the order shown on the page.
STEPS = [("audio", "Audio extracted"), ("transcript", "Transcribed"), ("video", "Video checked"),
         ("score", "Scored"), ("ai", "AI review")]

Progress = Callable[[str, str, str], None]  # (step key, "running"|"done"|"skipped"|"failed", detail)


def _noop(step: str, state: str, detail: str = "") -> None:
    pass


# ---------------------------------------------------------------- local stages (session A)

def _segments(video: Path, work_dir: Path, vtt: Path | None = None) -> list[dict]:
    """Transcript segments for excerpt selection: the platform transcript with speaker labels
    already replaced by Tutor / Child n, or the cached speech-to-text."""
    from src.transcribe import transcribe
    segs = transcribe(video, work_dir=work_dir)["segments"]
    if vtt:  # the transcript's speaker labels are names we know for certain: take them out first
        from src.redact import name_tokens, redact_with
        from src.vtt import parse_vtt, roles
        names = {t for label in roles(parse_vtt(vtt)) for t in name_tokens(label)}
        segs = [{**s, "text": redact_with(s["text"], names)} for s in segs]
    return segs


def _run_local(video: Path, work_dir: Path, progress: Progress, vtt: Path | None = None) -> tuple[dict, list[dict]]:
    from src import features, rubric
    feats = (features.compute_features(str(video), str(work_dir), progress, vtt_path=str(vtt)) if vtt
             else features.compute_features(str(video), str(work_dir), progress))
    result = rubric.score(feats)
    progress("score", "done", "")
    try:
        segs = _segments(video, work_dir, vtt)
    except Exception:
        segs = []
    return result, segs


# ---------------------------------------------------------------- AI layer

def _apply_ai(result: dict, ai: dict) -> dict:
    """Fold the validated LLM output in. rubric.apply_judgements attaches the four AI scores as a
    second opinion (the grade stays the rules' unless AI_AFFECTS_GRADE is on); text fields replace
    the rules' wording."""
    from src import rubric
    from src.explain import NOT_APPLICABLE
    judgements = ai.get("judgements") or {}
    apply = getattr(rubric, "apply_judgements", None)
    affects = getattr(rubric, "ai_affects_grade", None)
    basis = "rules only"
    if judgements and apply and affects:  # an older rubric without the switch would regrade, so skip it
        try:
            result = apply(result, judgements)
            result["judgements"] = judgements
            basis = "rules + AI judgement" if affects() else "rules (AI second opinion shown)"
        except Exception:
            result["meta"]["ai_note"] = "The AI's scores could not be attached; the rules-based result is shown."
    names = getattr(rubric, "SOFT", {})
    result["meta"]["ai_not_applicable"] = {names.get(k, k): j.get("note", "") for k, j in judgements.items()
                                           if j.get("score") == NOT_APPLICABLE}
    for key in ("summary", "reviewer_note"):
        if ai.get(key):
            result[key] = ai[key]
    if ai.get("strengths"):
        result["strengths"] = ai["strengths"]
    if ai.get("coaching_points"):
        result["coaching_points"] = ai["coaching_points"]
    result["meta"]["grade_basis"] = basis
    result["meta"]["excerpts_sent"] = ai["excerpts_sent"]
    if "llm" not in result["meta"]["layers_used"]:
        result["meta"]["layers_used"] = [*result["meta"]["layers_used"], "llm"]
    return result


def _ai_layer(result: dict, segs: list[dict], user_key: str, progress: Progress) -> dict:
    """Returns the (possibly regraded) result; on any failure the rules-only result comes back unchanged."""
    meta = result["meta"]
    shared_key = os.environ.get("LLM_API_KEY", "")
    key = user_key or shared_key
    if not key:
        meta["ai_status"] = "no_key"
        progress("ai", "skipped", "No API key set")
        return result
    reserved = False
    if not user_key:  # quota only applies to our own key
        if not usage.try_reserve():
            meta["ai_status"] = "quota_exhausted"
            progress("ai", "skipped", usage.LIMIT_MESSAGE)
            return result
        reserved = True
    progress("ai", "running", "")
    try:
        result = _apply_ai(result, review(result, segs, key))
        result["meta"]["ai_status"] = "ok"
        progress("ai", "done", "")
    except LLMUnavailable as e:
        if reserved:
            usage.release()
        meta["ai_status"], meta["ai_note"] = "failed", mask_secrets(str(e), key)
        progress("ai", "failed", meta["ai_note"])
    except Exception:  # never leak a stack trace or key to the page
        if reserved:
            usage.release()
        meta["ai_status"], meta["ai_note"] = "failed", "The AI review hit an unexpected problem; the rules-based result is shown."
        progress("ai", "failed", meta["ai_note"])
    return result


# ---------------------------------------------------------------- entry points

def run(video: str | Path, *, use_llm: bool = False, api_key: str = "", progress: Progress = _noop,
        work_dir: str | Path = WORK_DIR, vtt: str | Path | None = None) -> dict:
    """Assess one recording. Always returns the output-contract dict, or {"error": msg}."""
    video, work_dir = Path(video), Path(work_dir)
    progress("audio", "running", "")
    try:
        result, segs = _run_local(video, work_dir, progress, Path(vtt) if vtt else None)
    except Exception as e:
        from src.log import log_failure
        log_failure("analysis", e)
        return {"error": "The recording could not be analysed. Try again, or try another file or format."}
    result["meta"]["grade_basis"] = "rules only"
    if use_llm:
        result = _ai_layer(result, segs, api_key, progress)
    else:
        progress("ai", "skipped", "AI review is off")
    return result


def assess(ingested, *, use_llm: bool = False, api_key: str = "", progress: Progress = _noop) -> dict:
    """run() on an ingested upload or link, then delete what ingest created."""
    try:
        return run(ingested.path, use_llm=use_llm, api_key=api_key, progress=progress,
                   work_dir=ingested.work_dir, vtt=getattr(ingested, "transcript", None))
    finally:
        ingested.cleanup()


if __name__ == "__main__":
    from src.env import load_env
    load_env()
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = run(args[0], use_llm="--llm" in sys.argv, vtt=args[1] if len(args) > 1 else None,
              progress=lambda s, st, d: print(f"[{s}] {st} {d}".rstrip(), file=sys.stderr))
    print(json.dumps(out, indent=1))
