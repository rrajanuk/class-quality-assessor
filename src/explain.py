"""Optional LLM layer: judges rapport, warmth, introduction and conclusion, and
writes coaching points and the reviewer note.

Privacy: the model only ever receives short transcript excerpts that went through
redact.py, plus a few measurements (no grade or rule scores). No audio, video or images.
This module only returns scores and text. The grade comes from the rules; the four
judgement scores are shown as a second opinion (rubric.apply_judgements attaches them).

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
MAX_OUTPUT_TOKENS = 1800  # the review (4 judgements with evidence, 3 coaching points, a note) measured about 970
MAX_CHARS = 7000  # hard cap on transcript text sent per assessment

JUDGED = ("intro_rapport", "new_joiner_welcome", "energy_warmth", "conclusion")
NOT_APPLICABLE = "not_applicable"  # a judgement's score when the excerpts gave nothing to judge

ANCHORS = {
    "intro_rapport": ("greeting, rapport and a personal opening before teaching starts", [
        (5, "greets the children by name and chats with them (how they are, their day) for a few minutes before teaching"),
        (4, "warm, personal greeting and a short chat, then moves to the lesson"),
        (3, "a brief hello, then straight to content"),
        (1, "no greeting or rapport; starts teaching at once"),
        (0, "no opening at all in the excerpts")]),
    "new_joiner_welcome": ("new joiners are given time and encouragement to introduce themselves", [
        (5, "invites each new joiner to introduce themselves, gives them time, responds kindly and includes them afterwards"),
        (3, "acknowledges the new joiner, but the introduction is rushed or short"),
        (1, "a new joiner is present but is not given a chance to speak")]),
    "energy_warmth": ("encouraging, enthusiastic words. You are reading a transcript and cannot hear the voice, so do not "
                      "guess at tone or energy; judge only the words: praise, encouragement, enthusiasm", [
        (5, "frequent praise and encouragement in the words; praises children specifically, by name, for what they did; enthusiastic phrases"),
        (3, "some praise or encouragement, but sparse or only generic (just 'good')"),
        (1, "no praise or encouragement in the words; corrections without kindness")]),
    "conclusion": ("a proper wrap-up: recap of the lesson and a warm goodbye. Homework is scored separately by the rules, so do not count it for or against", [
        (5, "recaps what was learnt, checks understanding or praises the group, then says a warm, personal goodbye"),
        (3, "says the class is over and goodbye, with little or no recap"),
        (1, "the class just stops; no recap and no goodbye"),
        (0, "the closing excerpt shows no ending")]),
}


def _anchor_text() -> str:
    lines = []
    for key, (what, levels) in ANCHORS.items():
        lines.append(f"- {key}: {what}")
        lines += [f"    {n} = {text}" for n, text in levels]
    return "\n".join(lines)


SYSTEM = f"""You review one online class for children, as a coach for the tutor.
You are given a few measurements and short, name-redacted transcript excerpts, each line
starting with a [HH:MM:SS] timestamp. Judge only what the excerpts show, and call the
submit_review tool with your review.

Score four criteria from 0 to 5 using these anchors. Use the level that best matches
what happened; scores between the anchors (2, 4) are fine. A class that does what the 5
anchor describes deserves a 5. Do not hold back marks to look strict.
{_anchor_text()}
If the excerpts give nothing to judge a criterion on (for example no new joiner is present,
or the excerpts do not include the end of the class), do not give a low score: set
"not_applicable": true for that criterion, with a short reason, and leave the score out.
A low score means the tutor had the chance and did it badly, not that the moment is missing.
Each score needs one to three evidence items, each with a timestamp that appears in the
excerpts and a note saying what happened and why it counts.
Rules: cite only timestamps that appear in the excerpts; never invent facts, names or
numbers; no generic praise or criticism. Transcripts may be imperfect.
The class may be in English, Malayalam, Hindi or a mix. Judge it in whatever language is
used, and treat a greeting, question, praise or goodbye the same in any of them. Always
write your whole review in English.
Give two or three coaching points, a one-sentence summary and a 2-3 sentence reviewer note
in a reviewer's plain voice."""

_EVIDENCE = {"type": "array", "maxItems": 3, "items": {"type": "object", "properties": {
    "t": {"type": "string", "description": "HH:MM:SS from the excerpts"}, "note": {"type": "string"}},
    "required": ["t", "note"]}}
REVIEW_TOOL = {
    "name": "submit_review",
    "description": "Submit the review of this class.",
    "input_schema": {"type": "object", "properties": {
        "judgements": {"type": "object", "properties": {k: {"type": "object", "properties": {
            "score": {"type": "integer", "minimum": 0, "maximum": 5}, "evidence": _EVIDENCE,
            "not_applicable": {"type": "boolean", "description": "true when the excerpts give nothing to judge this on"},
            "reason": {"type": "string", "description": "why it is not applicable, in a few words"}}}
            for k in ANCHORS}},
        "summary": {"type": "string"},
        "strengths": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
        "coaching_points": {"type": "array", "maxItems": 3, "items": {"type": "object", "properties": {
            "t": {"type": "string"}, "what_happened": {"type": "string"}, "try_instead": {"type": "string"}},
            "required": ["t", "what_happened", "try_instead"]}},
        "reviewer_note": {"type": "string"}},
        "required": ["judgements", "summary", "coaching_points", "reviewer_note"]},
}

PARSE_LOG: list[dict] = []  # one entry per unusable reply, for reliability counts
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
    """Measurements only: counts, durations and timestamps. No grade, no rule scores, no pass/fail,
    so the model cannot anchor on the rules' opinion."""
    ch = result.get("children", {})
    facts = {
        "duration": hms(result["meta"]["duration_s"]),
        "children_talk_share": ch.get("talk_share"),
        "children_who_spoke": ch.get("distinct_speakers"),
        "camera_and_audio_measurements": [{"name": g["name"], "measured": g["evidence"], "t": g.get("t")}
                                          for g in result.get("gates", [])],
    }
    return json.dumps(facts, ensure_ascii=False)


def build_prompt(result: dict, excerpts: list[dict]) -> str:
    parts = ["MEASUREMENTS\n" + _facts(result)]
    for ex in excerpts:
        parts.append(f"EXCERPT ({ex['label']}, {ex['start']} to {ex['end']})\n" + "\n".join(l for _, l in ex["lines"]))
    return "\n\n".join(parts)


# ---------------------------------------------------------------- provider (the only vendor-specific code)

class _Unreadable(LLMUnavailable):
    """The reply did not contain a usable structured review; worth one retry."""


def _call_provider(system: str, user: str, api_key: str, model: str = MODEL) -> dict:
    """One structured review. The reply is forced through the submit_review tool, so the SDK hands
    back an object that follows REVIEW_TOOL's schema."""
    try:
        import anthropic
    except ImportError as e:  # pragma: no cover
        raise LLMUnavailable("The AI review needs the 'anthropic' package, which is not installed.") from e
    client = anthropic.Anthropic(api_key=api_key, timeout=60.0, max_retries=1)
    try:
        msg = client.messages.create(
            model=model, max_tokens=MAX_OUTPUT_TOKENS, system=system,
            thinking={"type": "disabled"},  # a forced tool choice needs thinking off
            output_config={"effort": "low"},
            tools=[REVIEW_TOOL], tool_choice={"type": "tool", "name": REVIEW_TOOL["name"]},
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
    LAST_USAGE.update(input_tokens=msg.usage.input_tokens, output_tokens=msg.usage.output_tokens)
    if msg.stop_reason == "refusal":
        raise LLMUnavailable("The AI provider declined to review this excerpt.")
    for blk in msg.content:
        if getattr(blk, "type", "") == "tool_use" and blk.name == REVIEW_TOOL["name"] and isinstance(blk.input, dict) and blk.input:
            return blk.input
    raise _Unreadable(f"no structured review in the reply (stop reason: {msg.stop_reason})")


def _structured(system: str, user: str, api_key: str) -> dict:
    """Call the provider; retry once if the reply was unusable. Auth, rate and network errors are not retried."""
    err: Exception | None = None
    for attempt in (1, 2):
        try:
            raw = _call_provider(system, user, api_key)
            if isinstance(raw, dict) and isinstance(raw.get("judgements"), dict):
                return raw
            err = _Unreadable("reply missing judgements")
        except _Unreadable as e:
            err = e
        PARSE_LOG.append({"attempt": attempt, "ok": False})
    raise LLMUnavailable("The AI review came back in an unreadable form.") from err


# ---------------------------------------------------------------- validation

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
        if j.get("not_applicable") is True or j.get("score") == NOT_APPLICABLE:
            judgements[key] = {"score": NOT_APPLICABLE, "evidence": [], "note": str(j.get("reason", ""))[:200]}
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
    out = validate(_structured(SYSTEM, prompt, api_key), allowed)
    out["excerpts_sent"] = len(excerpts)
    return out
