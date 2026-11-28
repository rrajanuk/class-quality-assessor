"""Optional LLM layer: judges rapport, warmth, introduction and conclusion, and
writes coaching points and the reviewer note.

Privacy: the model only ever receives short transcript excerpts that went through
redact.py, plus numbers from the rules-based result. No audio, video or images.
The grade is never changed here; it always comes from rubric.py.

The provider is chosen in one place, `_call_provider`. To switch provider, change
that function and MODEL below; nothing else in the app knows the vendor.
"""
from __future__ import annotations

import json
import os
import re

from src.common import hms
from src.redact import Redactor, leftovers, redact_segments

MODEL = os.environ.get("LLM_MODEL", "claude-haiku-5-5")
HEAD_S, TAIL_S = 300, 300  # opening and closing windows
QUESTION_WINDOW_S, MAX_QUESTION_STRETCHES = 45, 6
MAX_CHARS = 7000  # hard cap on transcript text sent per assessment

SYSTEM = """You review one online class for children, as a coach for the tutor.
You are given (1) measurements from an automatic rules-based check and (2) short,
name-redacted transcript excerpts, each line starting with a [HH:MM:SS] timestamp.
Judge only what the excerpts show: introduction and rapport, warmth and tone,
how questions are put to children, and how the class is concluded.
Rules: cite only timestamps that appear in the excerpts; never invent facts, names
or numbers; do not change the grade; no generic praise or criticism. Each point
says what happened, when, and why it counts. Transcripts may be imperfect.
Reply with one JSON object and nothing else:
{"summary": "one sentence",
 "strengths": ["short, specific, with a timestamp"],
 "coaching_points": [{"t": "HH:MM:SS", "what_happened": "...", "try_instead": "..."}],
 "reviewer_note": "2-3 plain sentences in a reviewer's voice",
 "ai_notes": [{"criterion": "rapport|warmth|introduction|conclusion", "t": "HH:MM:SS", "note": "..."}]}
Give two or three coaching points."""


class LLMUnavailable(Exception):
    """Plain-language reason the AI layer could not run; shown to the user."""


# ---------------------------------------------------------------- excerpts

def select_excerpts(segs: list[dict], duration: float) -> list[dict]:
    """Opening, closing and question stretches, within MAX_CHARS in total."""
    segs = [s for s in sorted(segs, key=lambda s: s["start"]) if s["text"].strip()]
    if not segs:
        return []
    first, last = segs[0]["start"], segs[-1]["end"]
    windows = [("opening", first, first + HEAD_S)]
    if last - TAIL_S > first + HEAD_S:
        windows.append(("closing", last - TAIL_S, last))
    taken = [(a, b) for _, a, b in windows]
    stretches = 0
    for q in segs:
        if stretches >= MAX_QUESTION_STRETCHES:
            break
        if not q["text"].rstrip().endswith("?"):
            continue
        a, b = q["start"], q["start"] + QUESTION_WINDOW_S
        if any(a < tb and b > ta for ta, tb in taken):
            continue
        windows.append(("questions", a, b))
        taken.append((a, b))
        stretches += 1
    out, budget = [], MAX_CHARS
    for label, a, b in windows:
        lines = []
        for s in segs:
            if a <= s["start"] < b:
                line = f"[{hms(s['start'])}] " + (f"{s['speaker']}: " if s.get("speaker") else "") + s["text"].strip()
                if len(line) + 1 > budget:
                    break
                budget -= len(line) + 1
                lines.append((hms(s["start"]), line))
        if lines:
            out.append({"label": label, "start": hms(a), "end": hms(b), "lines": lines})
    return out


def _facts(result: dict) -> str:
    """Numbers the model may cite, from the rules-based result. No free text from the recording."""
    ch = result.get("children", {})
    facts = {
        "grade_from_rules": result.get("grade"),
        "tutor_score": f"{result['tutor']['score']}/{result['tutor']['max']}",
        "children_score": f"{ch.get('score')}/{ch.get('max')} (estimate)",
        "children_talk_share": ch.get("talk_share"),
        "children_who_spoke": ch.get("distinct_speakers"),
        "gates": [{"name": g["name"], "passed": g["passed"], "evidence": g["evidence"]} for g in result.get("gates", [])],
        "tutor_criteria": [{"name": c["name"], "score": c["score"], "max": c["max"]} for c in result["tutor"]["criteria"]],
        "duration": hms(result["meta"]["duration_s"]),
    }
    return json.dumps(facts, ensure_ascii=False)


def build_prompt(result: dict, excerpts: list[dict]) -> str:
    parts = ["MEASUREMENTS\n" + _facts(result)]
    for ex in excerpts:
        parts.append(f"EXCERPT ({ex['label']}, {ex['start']} to {ex['end']})\n" + "\n".join(l for _, l in ex["lines"]))
    return "\n\n".join(parts)


# ---------------------------------------------------------------- provider (the only vendor-specific code)

def _call_provider(system: str, user: str, api_key: str, model: str = MODEL) -> str:
    try:
        import anthropic
    except ImportError as e:  # pragma: no cover
        raise LLMUnavailable("The AI review needs the 'anthropic' package, which is not installed.") from e
    client = anthropic.Anthropic(api_key=api_key, timeout=60.0, max_retries=1)
    try:
        msg = client.messages.create(
            model=model, max_tokens=2000, system=system,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": user}],
        )
    except anthropic.AuthenticationError as e:
        raise LLMUnavailable("The API key was not accepted. Check it and try again.") from e
    except anthropic.RateLimitError as e:
        raise LLMUnavailable("The AI provider is rate-limiting requests. Try again in a minute.") from e
    except anthropic.APIConnectionError as e:
        raise LLMUnavailable("Could not reach the AI provider.") from e
    except anthropic.APIStatusError as e:
        raise LLMUnavailable(f"The AI provider returned an error (status {e.status_code}).") from e
    if msg.stop_reason == "refusal":
        raise LLMUnavailable("The AI provider declined to review this excerpt.")
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


# ---------------------------------------------------------------- validation

def _json_object(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise LLMUnavailable("The AI review came back in an unreadable form.")
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise LLMUnavailable("The AI review came back in an unreadable form.") from e


def _norm_t(t: object) -> str:
    t = str(t).strip()
    if re.fullmatch(r"\d{1,2}:\d{2}", t):
        t = "00:" + t.zfill(5)
    return t


def validate(raw: dict, allowed: set[str]) -> dict:
    """Keep only what cites a timestamp we actually sent; trim to contract shape."""
    points = [{"t": _norm_t(p["t"]), "what_happened": str(p.get("what_happened", ""))[:400],
               "try_instead": str(p.get("try_instead", ""))[:400]}
              for p in raw.get("coaching_points", []) if isinstance(p, dict) and _norm_t(p.get("t", "")) in allowed]
    notes = [{"criterion": str(n.get("criterion", ""))[:20], "t": _norm_t(n["t"]), "note": str(n.get("note", ""))[:300]}
             for n in raw.get("ai_notes", []) if isinstance(n, dict) and _norm_t(n.get("t", "")) in allowed]
    return {
        "summary": str(raw.get("summary", ""))[:300],
        "strengths": [str(s)[:300] for s in raw.get("strengths", []) if isinstance(s, str)][:4],
        "coaching_points": points[:3],
        "reviewer_note": str(raw.get("reviewer_note", ""))[:700],
        "ai_notes": notes[:6],
    }


# ---------------------------------------------------------------- entry point

def review(result: dict, segments: list[dict], api_key: str, speakers: Redactor | None = None) -> dict:
    """Return the LLM-written fields plus how many excerpts were sent. Raises LLMUnavailable."""
    safe, names = redact_segments(segments, speakers)
    excerpts = select_excerpts(safe, result["meta"]["duration_s"])
    if not excerpts:
        raise LLMUnavailable("There was not enough transcribed speech for an AI review.")
    prompt = build_prompt(result, excerpts)
    if leftovers([prompt], names):  # never send if a known name survived redaction
        raise LLMUnavailable("The AI review was skipped because names could not be fully removed from the text.")
    allowed = {t for ex in excerpts for t, _ in ex["lines"]}
    out = validate(_json_object(_call_provider(SYSTEM, prompt, api_key)), allowed)
    out["excerpts_sent"] = len(excerpts)
    return out
