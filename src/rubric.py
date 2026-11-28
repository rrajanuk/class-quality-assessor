"""Stage 4: deterministic rubric. Measurements in, grade and timestamped evidence out.

`score(features)` takes the dict from `features.compute_features` and returns the
output contract. No model, no network, no API key.

Every threshold lives in the tables at the top of this file. They were set by
hand from ten graded samples, which is far too few to fit anything, so they are
kept coarse and explainable (see docs/findings.md).
"""
from __future__ import annotations

from src.common import hms

# Share of the available points needed for each grade.
GRADE_BANDS = [(0.72, "Excellent"), (0.58, "Good"), (0.44, "Average"), (0.0, "Poor")]
GRADES = ["Poor", "Average", "Good", "Excellent"]

# Compliance gates: (threshold, grade cap when failed).
CAMERA_MIN_FACE_SHARE = 0.25   # a face must be found in at least a quarter of sampled frames
CAMERA_CAP = "Poor"
LIGHT_MIN_FACE_LUMA = 60.0     # median brightness of the face region, 0-255
LIGHT_CAP = "Average"
AUDIO_MIN_SNR_DB = 20.0
AUDIO_MIN_SPEECH_SHARE = 0.15
AUDIO_CAP = "Average"

# The children's panel counts half when voices could not be told apart reliably.
CHILD_WEIGHT_LOW_RELIABILITY = 0.5


def _steps(value: float | None, cuts: list[float]) -> int:
    """Score 1-5: one point per cut reached (cuts ascending, four of them)."""
    if value is None:
        return 1
    return 1 + sum(value >= c for c in cuts)


def _crit(name: str, score: int, evidence: list[dict]) -> dict:
    return {"name": name, "score": int(max(0, min(5, score))), "max": 5, "evidence": evidence[:4]}


def _ev(t: str, note: str) -> dict:
    return {"t": t, "note": note}


def _hits(ev: dict, key: str, lo: float = 0, hi: float = 1e9) -> list[dict]:
    return [h for h in ev.get(key, []) if lo <= h["s"] < hi]


# ---------------------------------------------------------------- gates

def _gates(f: dict) -> tuple[list[dict], str]:
    v, a = f.get("visual", {}), f.get("audio", {})
    cap = "Excellent"
    gates = []

    def gate(name: str, passed: bool, evidence: str, fail_cap: str) -> None:
        nonlocal cap
        gates.append({"name": name, "passed": bool(passed), "evidence": evidence})
        if not passed and GRADES.index(fail_cap) < GRADES.index(cap):
            cap = fail_cap

    bg = v.get("bg_template_share")
    gates.append({"name": "Branded background present", "passed": True, "checked": False,
                  "evidence": ("Not confirmed automatically; please check by eye. "
                               + (f"The usual dark backdrop colours matched {bg:.0%} of frames with a face."
                                  if bg is not None else "No face frames to check."))})

    share = v.get("face_share") or 0.0
    gaps = v.get("no_face_stretches", [])
    longest = max(gaps, key=lambda g: g["seconds"]) if gaps else None
    note = f"A face was found in {share:.0%} of {v.get('frames', 0)} sampled frames"
    if longest:
        note += f"; longest stretch without one {longest['from']} to {longest['to']}"
    gate("Tutor camera on throughout", share >= CAMERA_MIN_FACE_SHARE, note, CAMERA_CAP)

    luma = v.get("face_luma_median")
    if luma is None:
        gate("Face visible and well lit", False, "No face could be measured", LIGHT_CAP)
    else:
        dim = v.get("face_dim_share") or 0.0
        gate("Face visible and well lit", luma >= LIGHT_MIN_FACE_LUMA,
             f"Face brightness {luma:.0f}/255 (median); dim in {dim:.0%} of frames with a face", LIGHT_CAP)

    snr, speech = a.get("snr_db", 0.0), a.get("speech_share", 0.0)
    gate("Audio and video clear", snr >= AUDIO_MIN_SNR_DB and speech >= AUDIO_MIN_SPEECH_SHARE,
         f"Speech {snr:.0f} dB above background; speech in {speech:.0%} of the recording; "
         f"{a.get('long_silences', 0)} silences over 10 s", AUDIO_CAP)
    return gates, cap


# ---------------------------------------------------------------- tutor delivery

def _tutor(f: dict) -> list[dict]:
    t, a = f.get("transcript", {}), f.get("audio", {})
    ev = t.get("evidence", {})
    dur = f.get("meta", {}).get("duration_s", 0)
    first = ev.get("greeting", [{}])[0].get("s", 0) if ev.get("greeting") else 0
    start = min([h["s"] for k in ("greeting", "rapport", "question") for h in ev.get(k, [])[:1]] or [0])
    out = []

    # 1. Introduction and rapport: greeting plus personal questions before teaching.
    greet = _hits(ev, "greeting", start, start + 300)
    rapport = _hits(ev, "rapport", start, start + 300)
    opening = t.get("opening_s", 0)
    s = 1 + bool(greet) + min(2, len(rapport)) + (opening >= 90)
    e = [_ev(h["t"], f"Greeting (\"{h['phrase']}\")") for h in greet[:1]]
    e += [_ev(h["t"], f"Rapport question (\"{h['phrase']}\")") for h in rapport[:2]]
    e.append(_ev(t.get("teach_start", "00:00:00"), f"Teaching began {opening} s after the first words"
                 + ("" if rapport else ", with no personal check-in before it")))
    out.append(_crit("Introduction and rapport", s, e))

    # 2. New joiners: only scoreable when one is mentioned; otherwise neutral.
    nj = ev.get("new_joiner", [])
    if nj:
        out.append(_crit("New joiners introduced", 3 + min(2, len(nj)),
                         [_ev(h["t"], f"New joiner or self-introduction mentioned (\"{h['phrase']}\")") for h in nj[:3]]))
    else:
        out.append(_crit("New joiners introduced", 3, [_ev(hms(first), "No new joiner was mentioned, so this is scored neutral")]))

    # 3. Questions, by name, to everyone.
    qpm = t.get("questions_per_min", 0.0)
    names, calls = t.get("names_capitalised", 0), t.get("name_calls_capitalised", 0)
    s = round((_steps(qpm, [0.5, 1.0, 1.5, 2.2]) + _steps(calls / max(1, dur / 600), [1, 3, 6, 10])) / 2 + 0.01)
    q = ev.get("question", [])
    e = [_ev(q[len(q) // 2]["t"] if q else "00:00:00",
             f"{t.get('questions', 0)} questions asked, {qpm:.1f} per minute"),
         _ev(q[0]["t"] if q else "00:00:00",
             f"About {names} different names used {calls} times in all")]
    out.append(_crit("Questions by name, everyone included", s, e))

    # 4. Tone and energy: praise and encouragement in words, liveliness in the voice.
    praise = t.get("praise_per_10min", 0.0)
    pitch = a.get("tutor_pitch_sd_semitones", a.get("all_pitch_sd_semitones"))
    s = round((_steps(praise, [3, 6, 10, 15]) * 2 + _steps(t.get("words_per_min"), [50, 70, 90, 110])) / 3 + 0.01)
    p = ev.get("praise", [])
    e = [_ev(h["t"], f"Praise (\"{h['phrase']}\")") for h in (p[:1] + p[len(p) // 2: len(p) // 2 + 1])]
    e.append(_ev(p[-1]["t"] if p else "00:00:00", f"Praise {praise:.0f} times per 10 minutes; "
                 f"{t.get('words_per_min', 0):.0f} words a minute; pitch varies by {pitch or 0:.1f} semitones"))
    out.append(_crit("Tone and energy", s, e))

    # 5. Conclusion and homework.
    end = dur or 1e9
    wrap = _hits(ev, "wrapup", end - 300)
    hw_late = _hits(ev, "homework", end - 600)
    hw_any = ev.get("homework", [])
    s = 1 + min(2, len(wrap)) + (2 if hw_late else 1 if hw_any else 0)
    e = [_ev(h["t"], f"Closing words (\"{h['phrase']}\")") for h in wrap[-2:]]
    e += [_ev(h["t"], f"Homework mentioned (\"{h['phrase']}\")") for h in (hw_late or hw_any)[-2:]]
    if not wrap:
        e.append(_ev(hms(max(0, end - 300)), "No closing words found in the last five minutes"))
    if not hw_any:
        e.append(_ev(hms(max(0, end - 600)), "Homework was not mentioned"))
    out.append(_crit("Conclusion and homework", s, e))

    # 6. Topic video or activity (bonus-like: counted from wording only).
    act = ev.get("activity", [])
    s = _steps(len(act) / max(1, dur / 600), [0.5, 1.5, 3, 5])
    e = [_ev(h["t"], f"Activity wording (\"{h['phrase']}\")") for h in (act[:1] + act[len(act) // 2: len(act) // 2 + 1])]
    e.append(_ev(act[-1]["t"] if act else "00:00:00", f"{len(act)} mentions of a puzzle, game, quiz or video"))
    out.append(_crit("Topic video or activity", s, e))
    return out


# ---------------------------------------------------------------- children's experience

def _children(f: dict) -> dict:
    c = f.get("children", {})
    dur = f.get("meta", {}).get("duration_s", 0) or 1
    share, n = c.get("talk_share", 0.0), c.get("distinct_speakers", 0)
    dist = c.get("turn_distribution", [])
    top2 = c.get("top_two_turn_share")
    turns_pm = c.get("child_turns", 0) / (dur / 60)
    crits = [
        _crit("Children's talk share", _steps(share, [0.08, 0.15, 0.22, 0.30]),
              [_ev("00:00:00", f"Voices other than the tutor's made up {share:.0%} of speech")]),
        _crit("How often children spoke", _steps(turns_pm, [1, 2, 3.5, 5]),
              [_ev("00:00:00", f"About {c.get('child_turns', 0)} turns by children, {turns_pm:.1f} a minute")]),
    ]
    if n <= 1:
        note = "One child's voice heard, so balance between children does not apply" if n else "No child's voice was picked out"
        crits.append(_crit("Balance of turns", 3 if n else 1, [_ev("00:00:00", note)]))
    else:
        top1 = max(d["turns"] for d in dist) / max(1, sum(d["turns"] for d in dist))
        crits.append(_crit("Balance of turns", 5 - _steps(top1, [0.5, 0.65, 0.8, 0.9]) + 1,
                           [_ev("00:00:00", f"{n} different voices; the most frequent took {top1:.0%} of turns")]))
    h1, h2 = c.get("child_seconds_h1"), c.get("child_seconds_h2")
    trend = ""
    if h1 is not None and h2 is not None and h1 + h2 > 0:
        ratio = h2 / max(1, h1)
        crits.append(_crit("Staying involved to the end", _steps(ratio, [0.3, 0.5, 0.7, 0.9]),
                           [_ev(hms(dur / 2), f"Children spoke for {h1} s in the first half and {h2} s in the second")]))
        trend = (f"Children spoke for about {h1} s in the first half and {h2} s in the second: "
                 + ("they stayed involved." if ratio >= 0.7 else "they were heard less as the class went on."))
    else:
        crits.append(_crit("Staying involved to the end", 1, [_ev("00:00:00", "Too little child speech to compare halves")]))
    return {"score": sum(x["score"] for x in crits), "max": 5 * len(crits),
            "reliability": c.get("reliability", "low"), "talk_share": share, "distinct_speakers": n,
            "turn_distribution": dist, "top_two_turn_share": top2, "trend": trend, "criteria": crits}


# ---------------------------------------------------------------- wording

_TRY = {
    "Introduction and rapport": "Spend the first two minutes greeting the children and asking each one something about their day before sharing the screen.",
    "New joiners introduced": "When someone new joins, pause and let them say their name and one thing about themselves.",
    "Questions by name, everyone included": "Put each question to one child by name and go round the whole group before repeating anyone.",
    "Tone and energy": "Praise the attempt out loud each time a child answers, and vary your voice when you move to a new idea.",
    "Conclusion and homework": "Keep the last three minutes for a recap, the homework and a proper goodbye.",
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
            points.append({"t": "00:00:00", "what_happened": f"{g['name']}: {g['evidence']}.",
                           "try_instead": "Fix this before the next class; it limits the grade whatever else goes well."})
    for c in sorted(crits, key=lambda c: c["score"]):
        if c["score"] <= 3 and len(points) < 3:
            e = c["evidence"][-1]
            points.append({"t": e["t"], "what_happened": f"{c['name']} scored {c['score']}/5: {e['note']}.",
                           "try_instead": _TRY[c["name"]]})
    return points[:3]


def _strengths(crits: list[dict]) -> list[str]:
    best = [c for c in sorted(crits, key=lambda c: -c["score"]) if c["score"] >= 4][:3]
    return [f"{c['name']} ({c['score']}/5): {c['evidence'][0]['note']} at {c['evidence'][0]['t']}" for c in best]


# ---------------------------------------------------------------- entry point

def score(features: dict) -> dict:
    """Returns the output contract without LLM fields filled."""
    gates, cap = _gates(features)
    tutor_crits = _tutor(features)
    children = _children(features)
    tutor = {"score": sum(c["score"] for c in tutor_crits), "max": 5 * len(tutor_crits), "criteria": tutor_crits}

    reliable = children["reliability"] == "estimate"
    w = 1.0 if reliable else CHILD_WEIGHT_LOW_RELIABILITY
    pct = (tutor["score"] + w * children["score"]) / (tutor["max"] + w * children["max"])
    raw = next(g for cut, g in GRADE_BANDS if pct >= cut)
    grade = GRADES[min(GRADES.index(raw), GRADES.index(cap))]

    margin = min(abs(pct - cut) for cut, _ in GRADE_BANDS[:-1])
    confidence = "high" if margin >= 0.06 and reliable else "low" if margin < 0.025 else "medium"
    failed = [g["name"].lower() for g in gates if not g["passed"]]
    summary = (f"{grade}: tutor delivery {tutor['score']}/{tutor['max']}, children's experience "
               f"{children['score']}/{children['max']} ({'estimate' if reliable else 'low-reliability estimate'})"
               + (f"; grade limited to {cap} because of: {', '.join(failed)}" if grade != raw else "")
               + (f"; compliance issue: {', '.join(failed)}" if failed and grade == raw else "") + ".")
    all_crits = tutor_crits + (children["criteria"] if reliable else [])
    return {
        "grade": grade, "confidence": confidence, "summary": summary,
        "gates": gates, "tutor": tutor, "children": children,
        "strengths": _strengths(all_crits),
        "coaching_points": _coaching(all_crits, gates),
        "reviewer_note": "",
        "meta": {"duration_s": features.get("meta", {}).get("duration_s", 0), "layers_used": ["local", "rubric"],
                 "excerpts_sent": 0, "score_share": round(pct, 3), "grade_before_gates": raw,
                 "language": features.get("meta", {}).get("language")},
    }
