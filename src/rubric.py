"""Stage 4: deterministic rubric. Measurements in, grade and timestamped evidence out.

`score(features)` takes the dict from `features.compute_features` and returns the
output contract. No model, no network, no API key.

Every threshold lives in the tables at the top of this file. They were set by
hand from ten graded samples, which is far too few to fit anything, so they are
kept coarse and explainable (see docs/findings.md).
"""
from __future__ import annotations

import copy
import os

from src.common import hms

# Share of the counted points needed for each grade: an average of 4, 3 and 2.25
# out of 5 across the counted criteria.
GRADE_BANDS = [(0.80, "Excellent"), (0.60, "Good"), (0.45, "Average"), (0.0, "Poor")]
GRADES = ["Poor", "Average", "Good", "Excellent"]

# Compliance gates: threshold and the grade cap when failed. A "tutor frame" is a
# sampled frame (after the first minute) whose speaker view shows the academy backdrop.
BACKDROP_MIN_SHARE = 0.10      # tutor frames as a share of sampled frames
BACKDROP_CAP = "Poor"
CAMERA_MAX_GAP_S = 900         # longest stretch with no tutor frame
CAMERA_MIN_FACE_SHARE = 0.25   # used instead when there is no backdrop to recognise the tutor by
# Flag only: a stretch without the tutor on screen can also be a child holding the
# speaker view, so it is shown as a warning with its timestamp and never caps the grade.
CAMERA_CAP = None
FACE_MIN_SHARE = 0.50          # share of tutor frames in which a face is found
LIGHT_MIN_FACE_LUMA = 60.0     # median brightness of the tutor's face region, 0-255
LIGHT_CAP = "Average"
FACE_NEVER_SHARE = 0.05        # below this the tutor's face is in effect never visible...
FACE_NEVER_CAP = "Poor"        # ...which is a more severe failure than partly visible or dim
AUDIO_MIN_SNR_DB = 20.0
AUDIO_MIN_SPEECH_SHARE = 0.15
AUDIO_CAP = "Average"
MIN_GATE_FRAMES = 12           # fewer frames than this after the first minute: visual gates are not judged

# Which criteria count towards the grade. On the ten graded samples only some of
# the rule-based scores moved with the reviewers' grades (docs/findings.md); the
# flat or misleading ones are still shown, with weight 0, but do not move the grade.
W_COUNTED = 1.0
W_CHILD_TURNS = 0.5            # children's speech is an estimate, so it counts half...
W_CHILD_TURNS_LOW = 0.25       # ...and a quarter when voices could not be told apart well
PLATFORM = "from platform transcript"   # children.reliability when speaker labels came from a .vtt
RELIABLE = ("estimate", PLATFORM)

# Conclusion: the five minutes up to the end of the lesson are scored on how much wrap-up there is.
CLOSING_S = 300                # the closing stretch that is scored
CLOSING_SHARE = 0.20           # the goodbye is looked for this far back: a recording can run on after the lesson
PARENT_TALK_MIN = 3            # lines with parent or scheduling words near the end that make it a parent discussion
BARE_PROMISE_SCORE = 3         # homework score when the tutor only said "I will give / send" with no homework word near it;
                               # never 5. Chosen after seeing both outcomes on the samples (docs/findings.md)
ONE_TO_ONE_SHARE = 0.90        # one child with more than this share of the turns: a one-to-one class
GHOST_TURN_SHARE = 0.02        # audio-only estimate: a voice with under this share of child turns ...
GHOST_SECONDS = 15             # ... and under this many seconds in total is not counted as a child
GOODBYE_EXCHANGE = 3           # this many goodbye lines is an exchange with the group, not a lone "bye"
CLOSING_PRAISE = 2             # praise phrases near the end that count as a warm close

# Language: speech-to-text is tuned to English, so wording scores are flagged otherwise.
ENGLISH_MIN_SHARE = 0.6        # below this share of the language vote, an "English" class is treated as mixed
AUDIO_QUIET_SNR_DB = 60.0      # above this the background is digital silence and the number means nothing
LANGUAGE_NAMES = {"en": "English", "ml": "Malayalam", "hi": "Hindi", "ta": "Tamil", "te": "Telugu", "kn": "Kannada",
                  "mr": "Marathi", "bn": "Bengali", "gu": "Gujarati", "pa": "Punjabi", "ur": "Urdu", "ar": "Arabic"}
LANGUAGE_WARNING = ("This class is mainly in {language}. Speech-to-text works best in English, so greeting, "
                    "question, conclusion and homework scores are less reliable.")

# The four soft criteria an AI review may re-judge: judgement key -> criterion name.
RULES_ONLY_TAIL = "; introduction, tone and conclusion estimated by rules, with no AI review."
SECOND_OPINION_TAIL = "; graded by rules, with an AI second opinion that does not change the grade."

SOFT = {"intro_rapport": "Introduction and rapport", "new_joiner_welcome": "New joiners introduced",
        "energy_warmth": "Tone and energy", "conclusion": "Conclusion"}


def _steps(value: float | None, cuts: list[float]) -> int:
    """Score 1-5: one point per cut reached (cuts ascending, four of them)."""
    if value is None:
        return 1
    return 1 + sum(value >= c for c in cuts)


def _crit(name: str, score: int, evidence: list[dict], weight: float = W_COUNTED) -> dict:
    """One criterion. `counted` is False when it is shown for information and does not move the grade."""
    seen, unique = set(), []
    for e in evidence:
        if (e["t"], e["note"]) not in seen:
            seen.add((e["t"], e["note"]))
            unique.append(e)
    return {"name": name, "score": int(max(0, min(5, score))), "max": 5, "weight": weight, "counted": bool(weight),
            "source": "rules", "evidence": unique[:4]}


def _ev(t: str, note: str) -> dict:
    return {"t": t, "note": note}


def _min(seconds: float) -> str:
    """A length of time in whole minutes, for sentences."""
    return "less than 1 min" if seconds < 45 else f"{max(1, round(seconds / 60))} min"


def _about(seconds: float) -> str:
    return _min(seconds) if seconds < 45 else f"about {_min(seconds)}"


def _class_start(f: dict) -> str:
    """Timestamp of the first words: where evidence about the whole class points."""
    return f.get("transcript", {}).get("first_speech") or "00:00:00"


def _hits(ev: dict, key: str, lo: float = 0, hi: float = 1e9) -> list[dict]:
    return [h for h in ev.get(key, []) if lo <= h["s"] < hi]


# ---------------------------------------------------------------- gates

def _gates(f: dict) -> tuple[list[dict], str]:
    """Four gates. status is "pass", "warning", "fail" or "not_judged"; only "fail" lowers the cap.

    `passed` stays a plain bool for callers that count it and is True unless the
    gate failed, so read `status` to tell a pass from a gate that was not judged.
    `t` is a moment to look at.
    """
    v, a = f.get("visual", {}), f.get("audio", {})
    cap = "Excellent"
    gates = []

    def gate(name: str, passed: bool | None, evidence: str, fail_cap: str | None, t: str | None) -> None:
        nonlocal cap
        status = "not_judged" if passed is None else "pass" if passed else "fail" if fail_cap else "warning"
        gates.append({"name": name, "passed": status != "fail", "status": status, "evidence": evidence,
                      "t": t or v.get("first_frame") or "00:00:00"})
        if status == "fail" and GRADES.index(fail_cap) < GRADES.index(cap):
            cap = fail_cap

    n, share = v.get("frames", 0), v.get("tutor_frame_share") or 0.0
    has_backdrop = share >= BACKDROP_MIN_SHARE
    if n < MIN_GATE_FRAMES:
        for name in ("Branded background present", "Tutor camera on throughout", "Face visible and well lit"):
            gate(name, None, f"Not enough video to judge: only {n} frames could be checked after the first minute",
                 "Excellent", None)
    elif has_backdrop:
        gate("Branded background present", True,
             f"The dark 8x8 backdrop was behind the tutor whenever the tutor was on screen "
             f"({share:.0%} of {n} sampled frames)", BACKDROP_CAP, v.get("first_tutor_frame"))
        gap = v.get("tutor_gap_longest_s", 0)
        gate("Tutor camera on throughout", gap < CAMERA_MAX_GAP_S,
             f"Tutor seen in {share:.0%} of sampled frames; the rest showed a child or a shared screen. "
             f"Longest stretch without the tutor: {_min(gap)}, from {v.get('tutor_gap_from')}.",
             CAMERA_CAP, v.get("tutor_gap_from"))
        seen, luma = v.get("tutor_face_share") or 0.0, v.get("tutor_face_luma_median")
        note = f"A face was found in {seen:.0%} of the frames showing the tutor's backdrop"
        if luma is not None:
            note += f"; face brightness {luma:.0f}/255 (median), dim in {v.get('tutor_face_dim_share') or 0:.0%} of them"
        never = seen < FACE_NEVER_SHARE
        if never:
            note += "; the tutor's face is in effect never visible"
        gate("Face visible and well lit", seen >= FACE_MIN_SHARE and (luma or 0) >= LIGHT_MIN_FACE_LUMA, note,
             FACE_NEVER_CAP if never else LIGHT_CAP,
             (v.get("tutor_no_face_at") if seen < FACE_MIN_SHARE else v.get("tutor_dim_face_at")) or v.get("first_tutor_frame"))
    else:
        gate("Branded background present", False,
             f"The dark 8x8 backdrop was recognised in {share:.0%} of {n} sampled frames; the speaker views show "
             "other backgrounds", BACKDROP_CAP, v.get("other_background_at"))
        # Without the backdrop the tutor cannot be told from the children on screen,
        # so these two fall back to any face in the speaker view and say so.
        seen, luma = v.get("face_share") or 0.0, v.get("face_luma_median")
        gate("Tutor camera on throughout", seen >= CAMERA_MIN_FACE_SHARE,
             f"No backdrop to recognise the tutor by; a face (tutor or child) was found in {seen:.0%} of sampled frames",
             CAMERA_CAP, v.get("other_background_at"))
        gate("Face visible and well lit", (luma or 0) >= LIGHT_MIN_FACE_LUMA,
             "No backdrop to recognise the tutor by; " + (f"median brightness of any face {luma:.0f}/255"
                                                          if luma is not None else "no face could be measured"),
             LIGHT_CAP, v.get("other_background_at"))

    snr, speech = a.get("snr_db", 0.0), a.get("speech_share", 0.0)
    level = "Background very quiet" if snr > AUDIO_QUIET_SNR_DB else f"Speech {snr:.0f} dB above background"
    gate("Audio and video clear", snr >= AUDIO_MIN_SNR_DB and speech >= AUDIO_MIN_SPEECH_SHARE,
         f"{level}; speech in {speech:.0%} of the recording; "
         f"{a.get('long_silences', 0)} silences over 10 s", AUDIO_CAP, a.get("longest_silence_from"))
    return gates, cap


# ---------------------------------------------------------------- tutor delivery

def _tutor(f: dict) -> list[dict]:
    t, a = f.get("transcript", {}), f.get("audio", {})
    ev = t.get("evidence", {})
    dur = f.get("meta", {}).get("duration_s", 0)
    t0 = _class_start(f)
    first = ev.get("greeting", [{}])[0].get("s", 0) if ev.get("greeting") else 0
    start = min([h["s"] for k in ("greeting", "rapport", "question") for h in ev.get(k, [])[:1]] or [0])
    out = []

    # 1. Introduction and rapport: greeting plus personal questions before teaching.
    greet = _hits(ev, "greeting", start, start + 300)
    rapport = _hits(ev, "rapport", start, start + 300)
    opening = t.get("opening_s", 0)
    s = 1 + bool(greet) + min(2, len(rapport)) + (opening >= 90)
    # The first line is the row's headline on the page: the strongest evidence first.
    began = _ev(t.get("teach_start", t0), f"Teaching began {_about(opening)} after the first words"
                + ("" if rapport else ", with no personal check-in before it"))
    e = [_ev(h["t"], f"Rapport question (\"{h['phrase']}\")") for h in rapport[:2]]
    e += [_ev(h["t"], f"Greeting (\"{h['phrase']}\")") for h in greet[:1]]
    e = e + [began] if rapport else [began] + e
    out.append(_crit("Introduction and rapport", s, e))

    # 2. New joiners: wording shows that one was mentioned, not whether they were given
    # time, so the rules leave this neutral and uncounted; an AI review can judge it.
    nj = ev.get("new_joiner", [])
    e = [_ev(h["t"], f"New joiner or self-introduction mentioned (\"{h['phrase']}\")") for h in nj[:2]]
    e.append(_ev(nj[0]["t"] if nj else t0, "Whether a new joiner was given time cannot be told from wording alone"
                 if nj else "No new joiner was mentioned"))
    out.append(_crit("New joiners introduced", 3, e, weight=0))

    # 3. Questions, by name, to everyone.
    qpm = t.get("questions_per_min", 0.0)
    names, calls = t.get("names_capitalised", 0), t.get("name_calls_capitalised", 0)
    s = round((_steps(qpm, [0.5, 1.0, 1.5, 2.2]) + _steps(calls / max(1, dur / 600), [1, 3, 6, 10])) / 2 + 0.01)
    q, checks = ev.get("question", []), ev.get("check_in", [])
    e = [_ev(q[len(q) // 2]["t"] if q else t0,
             f"{t.get('questions', 0)} questions asked, {qpm:.1f} per minute"
             + (f"; {len(checks)} quick check-ins (\"okay?\", \"right?\") counted separately" if checks else "")),
         _ev(q[0]["t"] if q else t0,
             f"About {names} different names used {calls} times in all")]
    out.append(_crit("Questions by name, everyone included", s, e))

    # 4. Tone and energy: praise and encouragement in words, liveliness in the voice.
    praise = t.get("praise_per_10min", 0.0)
    pitch = a.get("tutor_pitch_sd_semitones", a.get("all_pitch_sd_semitones"))
    s = round((_steps(praise, [3, 6, 10, 15]) * 2 + _steps(t.get("words_per_min"), [50, 70, 90, 110])) / 3 + 0.01)
    p = ev.get("praise", [])
    e = [_ev(p[-1]["t"] if p else t0, f"Praise {praise:.0f} times per 10 minutes; "
             f"{t.get('words_per_min', 0):.0f} words a minute; pitch varies by {pitch or 0:.1f} semitones")]
    e += [_ev(h["t"], f"Praise (\"{h['phrase']}\")") for h in (p[:1] + p[len(p) // 2: len(p) // 2 + 1])]
    out.append(_crit("Tone and energy", s, e))

    # 5. Conclusion: how much wrap-up there is in the five minutes up to the end of the lesson.
    # A goodbye alone is at most 3; recap or next-class wording, praise, or a goodbye exchange
    # with the group add a point each (two at most). The lesson usually ends with the recording.
    # When the last five minutes hold no goodbye, the last fifth of the recording is searched:
    # the lesson ended at the last goodbye there, or where a discussion with a parent begins
    # (several lines with parent or scheduling words). What follows the lesson is not scored.
    end = dur or 1e9
    look_from = max(0, end - max(CLOSING_S, CLOSING_SHARE * dur))
    byes = _hits(ev, "goodbye", look_from)
    parent_lines = _hits(ev, "parent_talk", byes[-1]["s"] if byes else look_from)
    parent = len(parent_lines) >= PARENT_TALK_MIN
    lesson_end, ended = end, None
    if not _hits(ev, "goodbye", end - CLOSING_S):
        ended = byes[-1] if byes else parent_lines[0] if parent else None
        if ended:
            lesson_end = ended["s"] + (30 if byes else 0)
    close_from = lesson_end - CLOSING_S
    bye, recap = _hits(ev, "goodbye", close_from, lesson_end), _hits(ev, "recap", close_from, lesson_end)
    late_praise = _hits(ev, "praise", close_from, lesson_end)
    extras = (len(bye) >= GOODBYE_EXCHANGE) + bool(recap) + (len(late_praise) >= CLOSING_PRAISE)
    e = [_ev(h["t"], f"Wrap-up wording (\"{h['phrase']}\")") for h in recap[-1:]]
    e += [_ev(h["t"], f"Goodbye (\"{h['phrase']}\")") for h in bye[-1:]]
    if ended:
        e.append(_ev(ended["t"], f"The lesson ended about here; the last {_min(end - ended['s'])} of the recording "
                     + ("sound like a discussion with a parent (words about timing or schedule) and are not scored"
                        if parent else "come after the goodbye and are not scored")))
    if len(late_praise) >= CLOSING_PRAISE:
        e.append(_ev(late_praise[-1]["t"], f"Praise {len(late_praise)} times in the closing five minutes"))
    if not bye:
        e.insert(0, _ev(hms(max(0, close_from)), "No goodbye or wrap-up found in the five minutes before the parent discussion"
                        if ended else f"No goodbye found in the last {_min(end - look_from)} of the recording"))
    elif not extras:
        e.insert(0, _ev(bye[-1]["t"], "A goodbye only: no recap, next-class or praise wording in the five minutes before it"))
    out.append(_crit("Conclusion", 1 + 2 * bool(bye) + min(2, extras), e))

    # 6. Homework: given near the end of the lesson, mentioned earlier only, or not at all.
    hw_late = _hits(ev, "homework", lesson_end - 600)
    hw_any = ev.get("homework", [])
    e = [_ev(h["t"], f"Homework mentioned (\"{h['phrase']}\")") for h in (hw_late or hw_any)[-2:]]
    if hw_any and not hw_late:
        e.insert(0, _ev(hms(max(0, lesson_end - 600)), "Homework was mentioned earlier, but not in the last ten minutes of the lesson"))
    promises = ev.get("promise", [])
    if not hw_any:
        e.append(_ev(promises[-1]["t"], f"\"{promises[-1]['phrase']}\" was said {len(promises)} times, but no homework word "
                     "(homework, practice, worksheet, assignment) was heard near it, so it counts as a promise, not as homework given")
                 if promises else _ev(hms(max(0, lesson_end - 600)), "Homework was not mentioned"))
    out.append(_crit("Homework given", 5 if hw_late else 3 if hw_any else BARE_PROMISE_SCORE if promises else 1, e))

    # 7. Topic video or activity (bonus-like: counted from wording only).
    act = ev.get("activity", [])
    s = _steps(len(act) / max(1, dur / 600), [0.5, 1.5, 3, 5])
    e = [_ev(act[-1]["t"] if act else t0, f"{len(act)} mentions of a puzzle, game, quiz or video")]
    e += [_ev(h["t"], f"Activity wording (\"{h['phrase']}\")") for h in (act[:1] + act[len(act) // 2: len(act) // 2 + 1])]
    out.append(_crit("Topic video or activity", s, e, weight=0))
    return out


# ---------------------------------------------------------------- children's experience

def _children(f: dict) -> dict:
    c = f.get("children", {})
    dur = f.get("meta", {}).get("duration_s", 0) or 1
    share, n = c.get("talk_share", 0.0), c.get("distinct_speakers", 0)
    dist = c.get("turn_distribution", [])
    top2 = c.get("top_two_turn_share")
    turns_pm = c.get("child_turns", 0) / (dur / 60)
    w_turns = W_CHILD_TURNS if c.get("reliability") in RELIABLE else W_CHILD_TURNS_LOW
    # Moments to point at; with no child speech at all, the first words of the class.
    ce = c.get("evidence", {})
    t0 = _class_start(f)
    first_t = ce.get("first_t", t0)
    long_note = (f"; the longest child turn, {ce['longest_turn_s']} s, starts here" if ce.get("longest_turn_s") else "")
    quiet_note = (f"; longest stretch with no child speaking: {ce['quiet_from']} to {ce['quiet_to']}"
                  if ce.get("quiet_s") else "")
    crits = [
        _crit("Children's talk share", _steps(share, [0.08, 0.15, 0.22, 0.30]),
              [_ev(ce.get("longest_turn_t", t0), f"Voices other than the tutor's made up {share:.0%} of speech" + long_note)],
              weight=0),
        _crit("How often children spoke", _steps(turns_pm, [1, 2, 3.5, 5]),
              [_ev(ce.get("quiet_from", first_t), f"About {c.get('child_turns', 0)} turns by children, "
                   f"{turns_pm:.1f} a minute" + quiet_note)], weight=w_turns),
    ]
    # The estimate from sound sometimes splits off a voice with a handful of very short turns.
    # Such a voice is not counted as a child; it is listed as Other speaker.
    ghosts: list[dict] = []
    if c.get("reliability") != PLATFORM and len(dist) >= 2:
        all_turns = sum(d["turns"] for d in dist)
        ghosts = [d for d in dist if d["turns"] < GHOST_TURN_SHARE * all_turns and d["seconds"] < GHOST_SECONDS]
        if ghosts:
            dist = [d for d in dist if d not in ghosts]
            n = len(dist)
            real_turns = sum(d["turns"] for d in dist)
            top2 = (round(sum(sorted((d["turns"] for d in dist), reverse=True)[:2]) / real_turns, 2)
                    if n >= 2 and real_turns else None)
    top1 = max((d["turns"] for d in dist), default=0) / max(1, sum(d["turns"] for d in dist))
    # One child, or one child with nearly all the turns: a one-to-one class. Balance between
    # children does not apply, and any other voice may be a parent, so it is not called a child.
    # Decided only from platform speaker labels: the estimate from sound finds too few voices
    # in a group class (docs/findings.md) to tell a one-to-one class from a group.
    one_to_one = c.get("reliability") == PLATFORM and (n == 1 or (n >= 2 and top1 > ONE_TO_ONE_SHARE))
    if one_to_one:
        main = max(dist, key=lambda d: d["turns"]) if dist else None
        others = [d for d in dist if d is not main]
        dist = ([main] if main else []) + [
            {**d, "speaker": "Other speaker" + (f" {i}" if len(others) > 1 else "")} for i, d in enumerate(others, 1)]
        top2 = None
    elif n <= 1:
        note = "One child's voice heard, so balance between children does not apply" if n else "No child's voice was picked out"
        crits.append(_crit("Balance of turns", 3 if n else 1, [_ev(first_t, note)], weight=0))
    else:
        crits.append(_crit("Balance of turns", 5 - _steps(top1, [0.5, 0.65, 0.8, 0.9]) + 1,
                           [_ev(first_t, f"{n} different voices; the most frequent took {top1:.0%} of turns")], weight=0))
    dist = dist + [{**d, "speaker": "Other speaker" + (f" {i}" if len(ghosts) > 1 else "")}
                   for i, d in enumerate(ghosts, 1)]
    who = "The child" if one_to_one else "Children"
    h1, h2 = c.get("child_seconds_h1"), c.get("child_seconds_h2")
    trend = ""
    if h1 is not None and h2 is not None and h1 + h2 > 0:
        ratio = h2 / max(1, h1)
        crits.append(_crit("Staying involved to the end", _steps(ratio, [0.3, 0.5, 0.7, 0.9]),
                           [_ev(hms(dur / 2), f"{who} spoke for {_about(h1)} in the first half and {_min(h2)} in the second")], weight=0))
        trend = (f"{who} spoke for {_about(h1)} in the first half and {_min(h2)} in the second: "
                 + (("the child" if one_to_one else "they") + " stayed involved." if ratio >= 0.7
                    else ("the child was" if one_to_one else "they were") + " heard less as the class went on."))
    else:
        crits.append(_crit("Staying involved to the end", 1, [_ev(hms(dur / 2), "Too little child speech to compare halves")], weight=0))
    return {"score": sum(x["score"] for x in crits), "max": 5 * len(crits),
            "reliability": c.get("reliability", "low"), "talk_share": share, "distinct_speakers": n,
            "class_type": "one_to_one" if one_to_one else "group", "top_turn_share": round(top1, 2) if n else None,
            "turn_distribution": dist, "top_two_turn_share": top2, "trend": trend, "criteria": crits}


# ---------------------------------------------------------------- wording

_TRY = {
    "Introduction and rapport": "Spend the first two minutes greeting the children and asking each one something about their day before sharing the screen.",
    "New joiners introduced": "When someone new joins, pause and let them say their name and one thing about themselves.",
    "Questions by name, everyone included": "Put each question to one child by name and go round the whole group before repeating anyone.",
    "Tone and energy": "Praise the attempt out loud each time a child answers, and vary your voice when you move to a new idea.",
    "Conclusion": "Keep the last three minutes for a recap of what was learnt and a proper goodbye.",
    "Homework given": "Set the homework out loud before the goodbye and say where you will share it.",
    "Topic video or activity": "Add one short puzzle, game or video on the topic so the children do something, not only listen.",
    "Children's talk share": "Ask more open questions and wait a few seconds longer for the answer.",
    "How often children spoke": "Break explanations into shorter steps with a question to a child after each.",
    "Balance of turns": "Call on the quieter children first, then open the question to the others.",
    "Staying involved to the end": "Plan an activity for the second half so the children are still answering near the end.",
}


def _coaching(crits: list[dict], gates: list[dict]) -> list[dict]:
    points = []
    for g in gates:
        if not g["passed"]:
            points.append({"t": g["t"], "what_happened": f"{g['name']}: {g['evidence']}.",
                           "try_instead": "Fix this before the next class; it limits the grade whatever else goes well."})
    for c in sorted((c for c in crits if c["weight"]), key=lambda c: c["score"]):
        if c["score"] <= 3 and len(points) < 3:
            e = c["evidence"][0]
            points.append({"t": e["t"], "what_happened": f"{c['name']} scored {c['score']}/5: {e['note']}.",
                           "try_instead": _TRY[c["name"]]})
    return points[:3]


def _ai_disagrees(c: dict) -> bool:
    """The AI second opinion is two or more points below the rules' score."""
    return c.get("ai_score") is not None and c["ai_score"] <= c.get("rules_score", c["score"]) - 2


def _strengths(crits: list[dict]) -> list[str]:
    best = [c for c in sorted(crits, key=lambda c: -c["score"])
            if c["score"] >= 4 and c["weight"] and not _ai_disagrees(c)][:3]
    return [f"{c['name']} ({c['score']}/5): {c['evidence'][0]['note']} at {c['evidence'][0]['t']}" for c in best]


# ---------------------------------------------------------------- grading

def _regrade(r: dict) -> dict:
    """Set grade, confidence, summary and totals from the criteria and gates already in r."""
    tutor, children, meta = r["tutor"], r["children"], r["meta"]
    crits = tutor["criteria"] + children["criteria"]
    tutor["score"] = sum(c["score"] for c in tutor["criteria"])
    children["score"] = sum(c["score"] for c in children["criteria"])
    pct = round(sum(c["weight"] * c["score"] for c in crits) / sum(c["weight"] * c["max"] for c in crits), 3)
    raw = next(g for cut, g in GRADE_BANDS if pct >= cut)
    cap = meta["gate_cap"]
    grade = GRADES[min(GRADES.index(raw), GRADES.index(cap))]

    judged = meta.get("judged_by_ai", [])
    unjudged = [g["name"].lower() for g in r["gates"] if g.get("status") == "not_judged"]
    margin = min(abs(pct - cut) for cut, _ in GRADE_BANDS[:-1])
    confidence = "low" if margin < 0.025 else "high" if margin >= 0.06 and judged and not unjudged else "medium"
    if meta.get("language_warning"):
        confidence = "low"  # the grade stands, but the wording scores behind it are less sure
    failed = [g["name"].lower() for g in r["gates"] if not g["passed"]]
    warned = [g["name"].lower() for g in r["gates"] if g.get("status") == "warning"]
    how = {"estimate": "estimate", PLATFORM: PLATFORM}.get(children["reliability"], "low-reliability estimate")
    r["grade"], r["confidence"] = grade, confidence
    r["summary"] = (f"{grade}: {pct:.0%} of the counted points; tutor delivery {tutor['score']}/{tutor['max']}, "
                    f"children's experience {children['score']}/{children['max']} "
                    f"({how})"
                    + (f"; grade limited to {cap} because of: {', '.join(failed)}" if grade != raw else "")
                    + (f"; compliance issue: {', '.join(failed)}" if failed and grade == raw else "")
                    + (f"; warning, not counted: {', '.join(warned)}" if warned else "")
                    + (f"; not enough video to judge: {', '.join(unjudged)}" if unjudged else "")
                    + ("; introduction, tone and conclusion judged by the AI review."
                       if judged else RULES_ONLY_TAIL))
    meta.update(score_share=pct, grade_before_gates=raw, soft_criteria_source="ai" if judged else "rules")
    return r


def ai_affects_grade() -> bool:
    """AI_AFFECTS_GRADE in the environment; off unless set to 1/true/yes/on."""
    return os.environ.get("AI_AFFECTS_GRADE", "").strip().lower() in ("1", "true", "yes", "on")


def _valid_judgements(judgements: dict) -> dict:
    """{key: (score 0-5, evidence)} for the usable entries; unknown keys and unusable scores are dropped."""
    out = {}
    for key in SOFT:
        j = (judgements or {}).get(key)
        if not isinstance(j, dict) or isinstance(j.get("score"), bool) or not isinstance(j.get("score"), (int, float)):
            continue
        ev = [_ev(str(e["t"]), str(e["note"])) for e in j.get("evidence") or []
              if isinstance(e, dict) and e.get("t") and e.get("note")]
        out[key] = (int(round(max(0, min(5, j["score"])))), ev[:4])
    return out


def _regrade_with_ai(result: dict, valid: dict) -> dict:
    """The experiment: AI scores replace the rules' soft estimates, count, and the grade is recomputed."""
    r = copy.deepcopy(result)
    by_name = {c["name"]: c for c in r["tutor"]["criteria"]}
    for key, (ai_score, ev) in valid.items():
        c = by_name[SOFT[key]]
        c.update(rules_score=c.get("rules_score", c["score"]), score=ai_score, ai_score=ai_score, ai_evidence=ev,
                 weight=W_COUNTED, source="ai", evidence=ev or c["evidence"])
    r["meta"]["judged_by_ai"] = list(valid)
    return _regrade(r)


def apply_judgements(result: dict, judgements: dict, affects_grade: bool | None = None) -> dict:
    """Attach an AI review's 0-5 scores for the four soft criteria (keys of SOFT).

    judgements: {key: {"score": 0-5, "evidence": [{"t": "HH:MM:SS", "note": ""}]}}. Unknown
    keys and unusable scores (for example "not applicable") are ignored. "conclusion" is the
    conclusion only; homework stays a rule. Returns a new dict.

    By default (AI_AFFECTS_GRADE unset) the AI is a second opinion: each judged criterion gets
    ai_score, ai_evidence and "source": "ai", while score, grade and confidence stay the rules'.
    meta.ai_view holds the grade the AI scores would have given and a note when it differs.
    With affects_grade=True (or AI_AFFECTS_GRADE=true) the AI scores replace the rules'
    estimates and the grade is recomputed; gates still cap it. Kept so the experiment can be rerun.
    """
    valid = _valid_judgements(judgements)
    regraded = _regrade_with_ai(result, valid)
    if ai_affects_grade() if affects_grade is None else affects_grade:
        return regraded

    r = copy.deepcopy(result)
    by_name = {c["name"]: c for c in r["tutor"]["criteria"]}
    for key, (ai_score, ev) in valid.items():
        by_name[SOFT[key]].update(ai_score=ai_score, ai_evidence=ev, source="ai")
    r["strengths"] = _strengths(r["tutor"]["criteria"] + r["children"]["criteria"])
    meta = r["meta"]
    meta["ai_scored"] = list(valid)
    if valid:
        differs = regraded["grade"] != r["grade"]
        meta["ai_view"] = {
            "grade": regraded["grade"], "score_share": regraded["meta"]["score_share"], "differs": differs,
            "note": (f"Second opinion: with the AI's scores, read from transcript excerpts only, the grade would be "
                     f"{regraded['grade']}, not {r['grade']}. The grade shown is the rules' grade." if differs else ""),
        }
        r["summary"] = r["summary"].replace(RULES_ONLY_TAIL, SECOND_OPINION_TAIL)
    return r


# ---------------------------------------------------------------- language

def language_name(code: str | None) -> str:
    return LANGUAGE_NAMES.get(code or "", "a language other than English")


def _language_warning(fmeta: dict) -> str | None:
    """A notice when the class is not mainly in English; None for an English class."""
    lang, share = fmeta.get("language"), fmeta.get("language_share")
    if not lang:
        return None
    if lang != "en":
        return LANGUAGE_WARNING.format(language=language_name(lang))
    if share is not None and 0 < share < ENGLISH_MIN_SHARE:
        others = {k: v for k, v in (fmeta.get("language_votes") or {}).items() if k != "en"}
        return LANGUAGE_WARNING.format(language=language_name(max(others, key=others.get) if others else None))
    return None


# ---------------------------------------------------------------- entry point

def score(features: dict) -> dict:
    """Returns the output contract without LLM fields filled."""
    gates, cap = _gates(features)
    tutor_crits = _tutor(features)
    children = _children(features)
    tutor = {"score": sum(c["score"] for c in tutor_crits), "max": 5 * len(tutor_crits), "criteria": tutor_crits}

    counted = tutor_crits + children["criteria"]
    fmeta = features.get("meta", {})
    warning = _language_warning(fmeta)
    return _regrade({
        "grade": "", "confidence": "", "summary": "",
        "gates": gates, "tutor": tutor, "children": children,
        "strengths": _strengths(counted),
        "coaching_points": _coaching(counted, gates),
        "reviewer_note": "",
        "meta": {"duration_s": features.get("meta", {}).get("duration_s", 0), "layers_used": ["local", "rubric"],
                 "excerpts_sent": 0, "gate_cap": cap, "language": fmeta.get("language"),
                 "transcript_source": fmeta.get("transcript_source", "speech-to-text"),
                 "speaker_source": fmeta.get("speaker_source", "audio"),
                 "questions": features.get("transcript", {}).get("questions", 0),
                 "check_ins": features.get("transcript", {}).get("check_ins", 0),
                 "language_name": language_name(fmeta.get("language")) if fmeta.get("language") else None,
                 **({"language_warning": warning} if warning else {})},
    })
