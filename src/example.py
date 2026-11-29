"""A made-up assessment in the output-contract shape: the page's "See an example report" and the
tests use it. Nothing here comes from a real recording."""


def _crit(name: str, score: int, evidence: list[tuple[str, str]], counted: bool = True, **extra) -> dict:
    return {"name": name, "score": score, "max": 5, "weight": 1.0 if counted else 0, "counted": counted,
            "source": "rules", "evidence": [{"t": t, "note": n} for t, n in evidence], **extra}


def sample_result() -> dict:
    return {
        "grade": "Good", "confidence": "medium",
        "summary": "A warm, well-paced class where two children did most of the talking.",
        "gates": [
            {"name": "Branded background present", "passed": True, "status": "pass", "t": "00:00:05",
             "evidence": "Backdrop recognised in 98% of sampled frames"},
            {"name": "Tutor camera on throughout", "passed": True, "status": "warning", "t": "00:31:40",
             "evidence": "Off from 00:31:40 to 00:34:05"},
            {"name": "Face visible and well lit", "passed": True, "status": "pass", "t": "00:00:05",
             "evidence": "Face found in 96% of frames; brightness 118/255"},
            {"name": "Audio and video clear", "passed": True, "status": "pass", "t": "00:00:05",
             "evidence": "Background very quiet; 2 silences over 10 s"},
        ],
        "tutor": {"score": 24, "max": 35, "criteria": [
            _crit("Introduction and rapport", 4, [("00:00:20", "Greeted the group and asked how everyone was"),
                                                  ("00:02:10", "Teaching began about 2 min after the first words")],
                  ai_score=4, ai_evidence=[{"t": "00:00:20", "note": "Asks two children about their day before starting"}]),
            _crit("New joiners introduced", 3, [("00:00:20", "No new joiner was mentioned")], counted=False),
            _crit("Questions by name, everyone included", 3, [("00:12:45", "64 questions asked, 1.2 per minute; 9 quick check-ins (\"okay?\", \"right?\") counted separately"),
                                                              ("00:12:45", "About 4 different names used 19 times in all")]),
            _crit("Tone and energy", 4, [("00:20:00", "Praise 7 times per 10 minutes; pitch varies by 6.1 semitones")],
                  ai_score=2, ai_evidence=[{"t": "00:41:05", "note": "Several answers get a flat \"ok\" and no follow-up"}]),
            _crit("Conclusion", 4, [("00:52:40", "Wrap-up wording (\"next class\")"), ("00:54:10", "Goodbye (\"bye\")")],
                  ai_score=4, ai_evidence=[{"t": "00:52:40", "note": "Recaps the lesson and says what comes next"}]),
            _crit("Homework given", 5, [("00:52:10", "Homework mentioned (\"homework\")")]),
            _crit("Topic video or activity", 1, [("00:25:30", "1 mention of a puzzle, game, quiz or video")], counted=False),
        ]},
        "children": {
            "score": 13, "max": 20, "reliability": "estimate",
            "talk_share": 0.27, "distinct_speakers": 4,
            "turn_distribution": [{"speaker": "CHILD_1", "turns": 22, "seconds": 410},
                                  {"speaker": "CHILD_2", "turns": 15, "seconds": 290},
                                  {"speaker": "CHILD_3", "turns": 6, "seconds": 130},
                                  {"speaker": "CHILD_4", "turns": 3, "seconds": 60}],
            "top_two_turn_share": 0.80,
            "class_type": "group",
            "trend": "Children spoke for about 7 min in the first half and 8 min in the second: they stayed involved.",
            "criteria": [
                _crit("Children's talk share", 4, [("00:15:00", "Voices other than the tutor's made up 27% of speech")], counted=False),
                _crit("How often children spoke", 3, [("00:33:10", "About 46 turns by children, 0.8 a minute; "
                                                       "longest stretch with no child speaking: 00:33:10 to 00:37:45")]),
                _crit("Balance of turns", 2, [("00:30:00", "4 different voices; the most frequent took 48% of turns")], counted=False),
                _crit("Staying involved to the end", 4, [("00:27:30", "Children spoke for about 7 min in the first half and 8 min in the second")],
                      counted=False),
            ],
        },
        "strengths": ["Warm opening at 00:00:20 that asked how the children were",
                      "Homework and a wrap-up in the closing five minutes"],
        "coaching_points": [
            {"t": "00:12:45", "what_happened": "Two children were never asked a question by name.",
             "try_instead": "Go round the group once before the activity."},
            {"t": "00:31:40", "what_happened": "The camera was off for about two and a half minutes.",
             "try_instead": "Check the camera before starting the next activity."},
            {"t": "00:38:20", "what_happened": "Most answers came from the same two children.",
             "try_instead": "Ask a quieter child first, then invite the others."},
        ],
        "reviewer_note": "Friendly, structured class with a clear close. Bring more of the children into the answers, "
                         "and keep the camera on through the activity.",
        "meta": {"duration_s": 3300, "layers_used": ["local", "rubric", "llm"], "excerpts_sent": 4,
                 "language": "en", "language_name": "English", "transcript_source": "speech-to-text", "speaker_source": "audio",
                 "grade_basis": "rules (AI second opinion shown)", "ai_status": "ok",
                 "ai_view": {"grade": "Average"},
                 "ai_not_applicable": {"New joiners introduced": "No new joiner appears in the excerpts"}},
    }
