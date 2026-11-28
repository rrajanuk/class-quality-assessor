"""apply_judgements: AI scores replace the rules' soft estimates, gates still cap."""
from src.rubric import SOFT, apply_judgements, score


def _features(backdrop: float = 0.5) -> dict:
    hit = lambda s, phrase: {"t": "00:00:10", "s": s, "phrase": phrase}
    return {
        "meta": {"duration_s": 3000},
        "visual": {"frames": 100, "tutor_frame_share": backdrop, "tutor_gap_longest_s": 100, "tutor_face_share": 0.9,
                   "tutor_face_luma_median": 110, "face_share": 0.9, "face_luma_median": 110},
        "audio": {"snr_db": 40, "speech_share": 0.7},
        "transcript": {"opening_s": 120, "questions_per_min": 1.6, "name_calls_capitalised": 40, "praise_per_10min": 11,
                       "words_per_min": 95,
                       "evidence": {"greeting": [hit(5, "hello")], "rapport": [hit(20, "how are you"), hit(40, "how was")],
                                    "wrapup": [hit(2950, "bye")], "homework": [hit(2900, "homework")]}},
        "children": {"talk_share": 0.2, "distinct_speakers": 1, "child_turns": 150, "reliability": "estimate"},
    }


LOW = {k: {"score": 1, "evidence": [{"t": "00:01:00", "note": "example"}]} for k in SOFT}


def test_rules_only_says_so():
    r = score(_features())
    assert r["grade"] in ("Good", "Excellent")
    assert r["meta"]["soft_criteria_source"] == "rules"
    assert all(isinstance(g["passed"], bool) for g in r["gates"])


def test_low_judgements_lower_the_grade_without_a_gate():
    before = score(_features())
    after = apply_judgements(before, LOW)
    assert after["grade"] == "Poor" and all(g["passed"] for g in after["gates"])
    assert before["grade"] != "Poor"  # the input is not changed
    assert after["meta"]["judged_by_llm"] == list(SOFT)
    crit = {c["name"]: c for c in after["tutor"]["criteria"]}
    assert crit["New joiners introduced"]["weight"] == 1.0 and crit["Tone and energy"]["source"] == "llm"
    assert crit["Tone and energy"]["evidence"] == [{"t": "00:01:00", "note": "example"}]


def test_gates_still_cap_and_bad_input_is_ignored():
    high = {k: {"score": 5, "evidence": []} for k in SOFT}
    assert apply_judgements(score(_features(backdrop=0.0)), high)["grade"] == "Poor"
    r = score(_features())
    odd = apply_judgements(r, {"intro_rapport": {"score": "five"}, "other": {"score": 0}, "conclusion": None})
    assert odd["grade"] == r["grade"] and odd["meta"]["judged_by_llm"] == []
