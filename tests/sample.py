"""A made-up assessment in the output-contract shape, for UI and report tests."""

def _crit(name: str, score: int, evidence: list[tuple[str, str]]) -> dict:
    return {"name": name, "score": score, "max": 5, "evidence": [{"t": t, "note": n} for t, n in evidence]}


def sample_result() -> dict:
    return {
        "grade": "Good", "confidence": "medium",
        "summary": "a warm, well-paced class where a few children did most of the talking.",
        "gates": [
            {"name": "Branded background present", "passed": True, "status": "pass", "t": "00:00:05", "evidence": "Visible in 98% of sampled frames"},
            {"name": "Tutor camera on throughout", "passed": True, "status": "warning", "t": "00:31:40", "evidence": "Off from 00:31:40 to 00:34:05"},
            {"name": "Face visible and well lit", "passed": True, "status": "pass", "t": "00:00:05", "evidence": "Face found in 96% of frames; brightness 118/255"},
            {"name": "Audio and video clear", "passed": True, "status": "pass", "t": "00:00:05", "evidence": "No dropouts longer than 2 s"},
        ],
        "tutor": {"score": 24, "max": 35, "criteria": [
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
        "reviewer_note": "friendly, structured class; bring more children into the answers.",
        "meta": {"duration_s": 3300, "layers_used": ["local", "rubric"], "excerpts_sent": 0},
    }
