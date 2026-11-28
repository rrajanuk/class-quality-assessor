"""Optional LLM layer: judges rapport, warmth, introduction and conclusion, and
writes coaching points and the reviewer note.

Privacy: the model only ever receives short transcript excerpts that went through
redact.py, plus numbers from the rules-based result. No audio, video or images.
This module only returns scores and text; rubric.apply_judgements turns the four
judgement scores into a grade, so the grading rule stays in one place (rubric.py).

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
MAX_OUTPUT_TOKENS = 1400  # the JSON (4 judgements with evidence, 2-3 coaching points, a note) measured about 830
MAX_CHARS = 7000  # hard cap on transcript text sent per assessment

JUDGED = ("intro_rapport", "new_joiner_welcome", "energy_warmth", "conclusion")

SYSTEM = """You review one online class for children, as a coach for the tutor.
You are given (1) measurements from an automatic rules-based check and (2) short,
name-redacted transcript excerpts, each line starting with a [HH:MM:SS] timestamp.
Judge only what the excerpts show. Score four criteria from 0 to 5 (0 = absent or
poor, 3 = adequate, 5 = excellent for young learners):
- intro_rapport: greeting, rapport and a personal opening before teaching starts
- new_joiner_welcome: new joiners are given time and encouragement to introduce themselves
- energy_warmth: energetic, pleasant, encouraging tone; specific praise
- conclusion: a proper wrap-up, recap and a warm goodbye. Homework is scored separately by the
  rules, so do not count it for or against the conclusion
Leave a criterion out if the excerpts contain nothing to judge it on (for example
no new joiner appears). Each score needs one to three evidence items, each with a
timestamp that appears in the excerpts and a note saying what happened and why it counts.
Rules: cite only timestamps that appear in the excerpts; never invent facts, names
or numbers; no generic praise or criticism. Transcripts may be imperfect.
Reply with one JSON object and nothing else:
{"judgements": {"intro_rapport": {"score": 0, "evidence": [{"t": "HH:MM:SS", "note": "..."}]}, "...": {}},
 "summary": "one sentence",
 "strengths": ["short, specific, with a timestamp"],
 "coaching_points": [{"t": "HH:MM:SS", "what_happened": "...", "try_instead": "..."}],
 "reviewer_note": "2-3 plain sentences in a reviewer's voice"}
Give two or three coaching points."""


LAST_USAGE: dict = {}  # token counts of the most recent call, for cost reporting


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
            model=model, max_tokens=MAX_OUTPUT_TOKENS, system=system,
            thinking={"type": "disabled"},  # accepted on Haiku 5.5 at effort high or below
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
    if msg.stop_reason == "max_tokens":
        raise LLMUnavailable("The AI review was cut off before it finished.")
    if msg.stop_reason == "refusal":
        raise LLMUnavailable("The AI provider declined to review this excerpt.")
    LAST_USAGE.update(input_tokens=msg.usage.input_tokens, output_tokens=msg.usage.output_tokens)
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
    judgements = {}
    raw_j = raw.get("judgements")
    for key in JUDGED:
        j = raw_j.get(key) if isinstance(raw_j, dict) else None
        if not isinstance(j, dict):
            continue
        evidence = [{"t": _norm_t(e["t"]), "note": str(e.get("note", ""))[:300]}
                    for e in j.get("evidence", []) if isinstance(e, dict) and _norm_t(e.get("t", "")) in allowed][:3]
        try:
            score = int(round(float(j.get("score"))))
        except (TypeError, ValueError):
            continue
        if evidence and 0 <= score <= 5:  # no valid evidence, no judgement
            judgements[key] = {"score": score, "evidence": evidence}
    return {
        "summary": str(raw.get("summary", ""))[:300],
        "strengths": [str(s)[:300] for s in raw.get("strengths", []) if isinstance(s, str)][:4],
        "coaching_points": points[:3],
        "reviewer_note": str(raw.get("reviewer_note", ""))[:700],
        "judgements": judgements,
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
