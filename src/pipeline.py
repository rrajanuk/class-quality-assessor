"""End to end: ingest -> local stages (session A) -> optional AI review -> result.

    python -m src.pipeline <video> [--llm]

Until A's compute_features(video_path, work_dir, progress) and rubric.score exist,
a clearly-labelled stub supplies a fake assessment (meta.stub = true) so the UI
can be built. `_local_ready()` decides; remove `_stub_*` once it returns True.
"""
from __future__ import annotations

import inspect
import json
import os
import sys
from pathlib import Path
from typing import Callable

from src import usage
from src.common import WORK_DIR
from src.explain import LLMUnavailable, review

# (key, label) in the order shown on the page.
STEPS = [("audio", "Audio extracted"), ("transcript", "Transcribed"), ("video", "Video checked"),
         ("score", "Scored"), ("ai", "AI review")]

Progress = Callable[[str, str, str], None]  # (step key, "running"|"done"|"skipped"|"failed", detail)


def _noop(step: str, state: str, detail: str = "") -> None:
    pass


# ---------------------------------------------------------------- session A adapter

def _local_ready() -> bool:
    """True once A's modules exist with the agreed signatures."""
    try:
        from src import features, rubric
        params = inspect.signature(features.compute_features).parameters
        return "video_path" in params and callable(getattr(rubric, "score", None))
    except Exception:
        return False


def _segments(video: Path) -> list[dict]:
    """Transcript segments (cached by A's transcribe) for excerpt selection. Speaker labels optional."""
    from src.transcribe import transcribe
    return transcribe(video)["segments"]


def _run_local(video: Path, work_dir: Path, progress: Progress) -> tuple[dict, list[dict], bool]:
    """Returns (assessment, transcript segments, is_stub)."""
    if _local_ready():
        from src import features, rubric
        feats = features.compute_features(str(video), str(work_dir), lambda *a, **k: None)
        progress("audio", "done", ""), progress("transcript", "done", ""), progress("video", "done", "")
        result = rubric.score(feats)
        progress("score", "done", "")
        try:
            segs = _segments(video)
        except Exception:
            segs = []
        return result, segs, False
    return _stub_run(video, progress)


# ---------------------------------------------------------------- stub (remove when A lands)

def _stub_run(video: Path, progress: Progress) -> tuple[dict, list[dict], bool]:
    for key in ("audio", "transcript", "video", "score"):
        progress(key, "done", "stub")
    return _stub_assessment(), _stub_segments(), True


def _stub_segments() -> list[dict]:
    """Invented, name-free lines so the AI layer can be exercised end to end."""
    lines = ["Hello everyone, welcome to class.", "How is everyone today?", "Today we will practise openings.",
             "Can you tell me what the king can do?", "Very good. Let us try another one.",
             "Homework for today is two puzzles.", "Thank you all, see you next time."]
    return [{"start": 20.0 + i * 150, "end": 30.0 + i * 150, "text": t} for i, t in enumerate(lines)]


def _crit(name: str, score: int, evidence: list[tuple[str, str]]) -> dict:
    return {"name": name, "score": score, "max": 5, "evidence": [{"t": t, "note": n} for t, n in evidence]}


def _stub_assessment() -> dict:
    return {
        "grade": "Good", "confidence": "medium",
        "summary": "SAMPLE DATA: a warm, well-paced class where a few children did most of the talking.",
        "gates": [
            {"name": "Branded background present", "passed": True, "evidence": "Visible in 98% of sampled frames"},
            {"name": "Tutor camera on throughout", "passed": False, "evidence": "Off from 00:31:40 to 00:34:05"},
            {"name": "Face visible and well lit", "passed": True, "evidence": "Face found in 96% of frames; brightness 118/255"},
            {"name": "Audio and video clear", "passed": True, "evidence": "No dropouts longer than 2 s"},
        ],
        "tutor": {"score": 21, "max": 30, "criteria": [
            _crit("Introduction and rapport", 4, [("00:00:20", "Greeted the group and asked how everyone was; 2 min before teaching began")]),
            _crit("New joiners introduced", 3, [("00:03:10", "One new joiner invited to introduce themselves")]),
            _crit("Questions by name, everyone included", 3, [("00:12:45", "6 questions put by name; 2 children never named")]),
            _crit("Tone and energy", 4, [("00:20:00", "Pitch variation 34 Hz, above the sample median")]),
            _crit("Conclusion and homework", 4, [("00:52:10", "Homework set at 00:52:10; wrap-up in last 5 minutes")]),
            _crit("Topic video or activity", 3, [("00:25:30", "Puzzle activity run for 6 minutes")]),
        ]},
        "children": {
            "score": 11, "max": 20, "reliability": "estimate",
            "talk_share": 0.27, "distinct_speakers": 4,
            "turn_distribution": [{"speaker": "CHILD_1", "turns": 22, "seconds": 140},
                                  {"speaker": "CHILD_2", "turns": 15, "seconds": 90},
                                  {"speaker": "CHILD_3", "turns": 6, "seconds": 35},
                                  {"speaker": "CHILD_4", "turns": 3, "seconds": 12}],
            "top_two_turn_share": 0.80,
            "trend": "Answers grew from 3 to 5 words on average between the first and second half.",
            "criteria": [_crit("Children's talk share", 3, [("00:15:00", "Children spoke for 27% of speech time")]),
                         _crit("Balance of turns", 2, [("00:30:00", "Two children took 80% of turns")])],
        },
        "strengths": ["Warm opening at 00:00:20 that named the group and asked how they were",
                      "Homework and a wrap-up in the last five minutes"],
        "coaching_points": [
            {"t": "00:12:45", "what_happened": "Two children were never asked a question by name.", "try_instead": "Go round the group once before the activity."},
            {"t": "00:31:40", "what_happened": "Camera was off for about 2.5 minutes.", "try_instead": "Check the camera before starting the next activity."},
            {"t": "00:38:20", "what_happened": "Most answers came from the same two children.", "try_instead": "Ask a quieter child first, then invite others."},
        ],
        "reviewer_note": "SAMPLE DATA: friendly, structured class; bring more children into the answers.",
        "meta": {"duration_s": 3300, "layers_used": ["local", "rubric"], "excerpts_sent": 0},
    }


# ---------------------------------------------------------------- AI layer

def _apply_ai(result: dict, ai: dict) -> None:
    """Fold the validated LLM fields in. The grade and scores are never touched."""
    for key in ("summary", "reviewer_note"):
        if ai.get(key):
            result[key] = ai[key]
    if ai.get("strengths"):
        result["strengths"] = ai["strengths"]
    if ai.get("coaching_points"):
        result["coaching_points"] = ai["coaching_points"]
    result["ai_notes"] = ai.get("ai_notes", [])
    result["meta"]["excerpts_sent"] = ai["excerpts_sent"]
    result["meta"]["layers_used"] = [*result["meta"]["layers_used"], "llm"]


def _ai_layer(result: dict, segs: list[dict], user_key: str, progress: Progress) -> None:
    meta = result["meta"]
    shared_key = os.environ.get("LLM_API_KEY", "")
    key = user_key or shared_key
    if not key:
        meta["ai_status"] = "no_key"
        progress("ai", "skipped", "No API key set")
        return
    reserved = False
    if not user_key:  # quota only applies to our own key
        if not usage.try_reserve():
            meta["ai_status"] = "quota_exhausted"
            progress("ai", "skipped", usage.LIMIT_MESSAGE)
            return
        reserved = True
    progress("ai", "running", "")
    try:
        _apply_ai(result, review(result, segs, key))
        meta["ai_status"] = "ok"
        progress("ai", "done", "")
    except LLMUnavailable as e:
        if reserved:
            usage.release()
        meta["ai_status"], meta["ai_note"] = "failed", str(e)
        progress("ai", "failed", str(e))
    except Exception:  # never leak a stack trace or key to the page
        if reserved:
            usage.release()
        meta["ai_status"], meta["ai_note"] = "failed", "The AI review hit an unexpected problem; the rules-based result is shown."
        progress("ai", "failed", meta["ai_note"])


# ---------------------------------------------------------------- entry points

def run(video: str | Path, *, use_llm: bool = False, api_key: str = "", progress: Progress = _noop,
        work_dir: str | Path = WORK_DIR) -> dict:
    """Assess one recording. Always returns the output-contract dict, or {"error": msg}."""
    video, work_dir = Path(video), Path(work_dir)
    progress("audio", "running", "")
    try:
        result, segs, stub = _run_local(video, work_dir, progress)
    except Exception as e:
        return {"error": f"The recording could not be analysed ({type(e).__name__}). Try another file or format."}
    result["meta"]["stub"] = stub
    if stub:
        result["meta"]["layers_used"] = ["stub"]
    if use_llm:
        _ai_layer(result, segs, api_key, progress)
    else:
        progress("ai", "skipped", "AI review is off")
    return result


def assess(ingested, *, use_llm: bool = False, api_key: str = "", progress: Progress = _noop) -> dict:
    """run() on an ingested upload or link, then delete what ingest created."""
    try:
        return run(ingested.path, use_llm=use_llm, api_key=api_key, progress=progress)
    finally:
        ingested.cleanup()


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = run(args[0], use_llm="--llm" in sys.argv,
              progress=lambda s, st, d: print(f"[{s}] {st} {d}".rstrip(), file=sys.stderr))
    print(json.dumps(out, indent=1))
