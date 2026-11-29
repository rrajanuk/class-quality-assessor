"""apply_judgements: a second opinion by default; with affects_grade the AI scores regrade, gates still cap."""
from src.rubric import SOFT, apply_judgements, score


def _features(backdrop: float = 0.5, frames: int = 100) -> dict:
    hit = lambda s, phrase: {"t": "00:00:10", "s": s, "phrase": phrase}
    return {
        "meta": {"duration_s": 3000},
        "visual": {"frames": frames, "first_frame": "00:01:10", "tutor_gap_from": "00:20:10", "other_background_at": "00:01:30", "tutor_frame_share": backdrop, "tutor_gap_longest_s": 100, "tutor_face_share": 0.9,
                   "tutor_face_luma_median": 110, "face_share": 0.9, "face_luma_median": 110},
        "audio": {"snr_db": 40, "speech_share": 0.7},
        "transcript": {"first_speech": "00:00:05", "opening_s": 120, "questions_per_min": 1.6, "name_calls_capitalised": 40, "praise_per_10min": 11,
                       "words_per_min": 95,
                       "evidence": {"greeting": [hit(5, "hello")], "rapport": [hit(20, "how are you"), hit(40, "how was")],
                                    "goodbye": [hit(2950, "bye")], "recap": [hit(2940, "next class")], "homework": [hit(2900, "homework")]}},
        "children": {"evidence": {"first_t": "00:00:30", "longest_turn_t": "00:10:00", "longest_turn_s": 9,
                                  "quiet_s": 200, "quiet_from": "00:30:00", "quiet_to": "00:33:20"},
                     "talk_share": 0.2, "distinct_speakers": 1, "child_turns": 150, "reliability": "estimate"},
    }


LOW = {k: {"score": 1, "evidence": [{"t": "00:01:00", "note": "example"}]} for k in SOFT}


def test_rules_only_says_so():
    r = score(_features())
    assert r["grade"] in ("Good", "Excellent")
    assert r["meta"]["soft_criteria_source"] == "rules"
    assert all(isinstance(g["passed"], bool) for g in r["gates"])


def test_low_judgements_lower_the_grade_without_a_gate():
    before = score(_features())
    after = apply_judgements(before, LOW, affects_grade=True)
    assert after["grade"] == "Poor" and all(g["passed"] for g in after["gates"])
    assert before["grade"] != "Poor"  # the input is not changed
    assert after["meta"]["judged_by_ai"] == list(SOFT)
    crit = {c["name"]: c for c in after["tutor"]["criteria"]}
    assert crit["New joiners introduced"]["weight"] == 1.0 and crit["Tone and energy"]["source"] == "ai"
    assert crit["Homework given"]["source"] == "rules" and crit["Conclusion"]["source"] == "ai"
    assert crit["Tone and energy"]["evidence"] == [{"t": "00:01:00", "note": "example"}]


def test_gates_still_cap_and_bad_input_is_ignored():
    high = {k: {"score": 5, "evidence": []} for k in SOFT}
    assert apply_judgements(score(_features(backdrop=0.0)), high, affects_grade=True)["grade"] == "Poor"
    r = score(_features())
    odd_in = {"intro_rapport": {"score": "five"}, "other": {"score": 0}, "conclusion": None}
    odd = apply_judgements(r, odd_in, affects_grade=True)
    assert odd["grade"] == r["grade"] and odd["meta"]["judged_by_ai"] == []
    assert "ai_view" not in apply_judgements(r, odd_in)["meta"]


def test_by_default_the_ai_is_a_second_opinion_that_does_not_change_the_grade(monkeypatch):
    monkeypatch.delenv("AI_AFFECTS_GRADE", raising=False)
    before = score(_features())
    after = apply_judgements(before, LOW)
    assert (after["grade"], after["confidence"]) == (before["grade"], before["confidence"])
    assert after["meta"]["score_share"] == before["meta"]["score_share"]
    assert after["meta"]["soft_criteria_source"] == "rules"
    for b, a in zip(before["tutor"]["criteria"], after["tutor"]["criteria"]):
        assert (a["score"], a["weight"], a["evidence"]) == (b["score"], b["weight"], b["evidence"])
    crit = {c["name"]: c for c in after["tutor"]["criteria"]}
    tone = crit["Tone and energy"]
    assert tone["source"] == "ai" and tone["ai_score"] == 1 and tone["ai_evidence"] == [{"t": "00:01:00", "note": "example"}]
    assert "ai_score" not in crit["Homework given"]
    view = after["meta"]["ai_view"]
    assert view["grade"] == "Poor" and view["differs"] and "Poor" in view["note"]
    assert "second opinion" in after["summary"]


def test_env_switch_restores_the_regrading(monkeypatch):
    monkeypatch.setenv("AI_AFFECTS_GRADE", "true")
    assert apply_judgements(score(_features()), LOW)["grade"] == "Poor"


def test_camera_gap_is_a_warning_that_does_not_cap():
    f = _features()
    f["visual"]["tutor_gap_longest_s"] = 1200
    r = score(f)
    cam = r["gates"][1]
    assert cam["status"] == "warning" and cam["passed"] and cam["t"] == "00:20:10"
    assert r["meta"]["gate_cap"] == "Excellent" and "warning" in r["summary"]


def test_face_never_visible_caps_at_poor_and_partly_visible_at_average():
    f = _features()
    f["visual"]["tutor_face_share"] = 0.3
    assert score(f)["meta"]["gate_cap"] == "Average"
    f["visual"]["tutor_face_share"] = 0.0
    assert score(f)["meta"]["gate_cap"] == "Poor"


def _stamps(r: dict) -> list[str]:
    crits = r["tutor"]["criteria"] + r["children"]["criteria"]
    return ([e["t"] for c in crits for e in c["evidence"]] + [p["t"] for p in r["coaching_points"]]
            + [g["t"] for g in r["gates"]])


def test_rules_only_evidence_has_real_timestamps():
    for r in (score(_features()), score(_features(backdrop=0.0))):
        assert r["coaching_points"] and "00:00:00" not in _stamps(r)
    assert score(_features(backdrop=0.0))["coaching_points"][0]["t"] == "00:01:30"


def test_short_clip_gates_are_not_judged_and_do_not_cap():
    r = score(_features(backdrop=0.0, frames=5))
    visual = r["gates"][:3]
    assert all(g["status"] == "not_judged" and g["passed"] and "Not enough video" in g["evidence"] for g in visual)
    assert r["gates"][3]["status"] == "pass"
    assert r["meta"]["gate_cap"] == "Excellent" and r["grade"] == r["meta"]["grade_before_gates"]
    assert "not enough video to judge" in r["summary"]
