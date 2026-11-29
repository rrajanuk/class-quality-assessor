"""Homework wording, check-ins, the lesson's real ending, one-to-one classes, and the page for each."""
import os

from streamlit.testing.v1 import AppTest

from src import report
from src.example import sample_result
from src.features import _evidence, homework_hits, question_kind, transcript_features
from src.rubric import PLATFORM, score
from tests.test_rubric import _features

APP = os.path.join(os.path.dirname(__file__), "..", "app.py")


def _segs(*lines: tuple[float, str]) -> list[dict]:
    return [{"start": t, "end": t + 4, "text": text} for t, text in lines]


def _crit(result: dict, name: str) -> dict:
    return next(c for c in result["tutor"]["criteria"] + result["children"]["criteria"] if c["name"] == name)


# ---------------------------------------------------------------- homework

def test_a_bare_promise_is_not_homework():
    bare: list = []
    segs = _segs((10, "I will give you one more chance."), (200, "Now move the rook."))
    assert homework_hits(segs, bare=bare) == [] and len(bare) == 1
    assert transcript_features(segs, 300)["homework_any"] == 0


def test_a_promise_with_a_homework_word_next_to_it_counts():
    same = _segs((10, "I will give some puzzles to solve."))
    nxt = _segs((10, "I will send it."), (15, "Finish the worksheet before Friday."))
    far = _segs((10, "I will send it."), (300, "Finish the worksheet before Friday."))
    assert len(homework_hits(same)) == 1
    assert [p for _, p in homework_hits(nxt)] == ["i will send ... worksheet", "worksheet"]
    assert [p for _, p in homework_hits(far)] == ["worksheet"]
    assert len(homework_hits(_segs((5, "ഹോംവർക്ക് ചെയ്യണം")))) == 1 and len(homework_hits(_segs((5, "होमवर्क करना")))) == 1


def test_a_bare_promise_scores_as_a_promise_not_as_homework_given():
    f = _features()
    f["transcript"]["evidence"].update({"homework": [], "promise": [{"t": "00:48:00", "s": 2880, "phrase": "i will give"}]})
    c = _crit(score(f), "Homework given")
    assert c["score"] == 3 and "no homework word" in c["evidence"][0]["note"]
    f["transcript"]["evidence"]["promise"] = []
    assert _crit(score(f), "Homework given")["score"] == 1


# ---------------------------------------------------------------- questions and check-ins

def test_tag_words_are_check_ins_not_questions():
    assert question_kind("This is the rook, okay?") == "check_in"
    assert question_kind("Right?") == "check_in"
    assert question_kind("Where does the bishop go?") == "question"
    assert question_kind("You move here, right? Which piece is this?") == "question"
    assert question_kind("Is it?") == "question" and question_kind("This is a cat.") == ""
    segs = _segs((1, "Okay?"), (10, "What is this?"), (20, "Move it here, right?"))
    t = transcript_features(segs, 60)
    assert (t["questions"], t["check_ins"]) == (1, 2)
    ev = _evidence(segs)
    assert len(ev["question"]) == 1 and len(ev["check_in"]) == 2


def test_result_says_where_words_and_speakers_came_from():
    f = _features()
    f["transcript"].update({"questions": 80, "check_ins": 30})
    f["transcript"]["evidence"]["check_in"] = [{"t": "00:05:00", "s": 300}] * 30
    f["meta"].update({"transcript_source": "speech-to-text", "speaker_source": "platform transcript"})
    r = score(f)
    assert "30 quick check-ins" in _crit(r, "Questions by name, everyone included")["evidence"][0]["note"]
    assert r["meta"]["check_ins"] == 30
    assert report.sources_text(r["meta"]) == "words from our speech-to-text, speakers from the platform transcript"
    assert "the sound (estimate)" in report.sources_text(score(_features())["meta"])


# ---------------------------------------------------------------- conclusion

def test_goodbye_before_a_long_tail_is_still_the_conclusion():
    f = _features()                      # 50 min; goodbye and recap moved to minute 42, then parent talk
    hit = lambda s, phrase: {"t": f"00:{s // 60:02d}:{s % 60:02d}", "s": s, "phrase": phrase}
    f["transcript"]["evidence"].update({
        "goodbye": [hit(2520, "bye")], "recap": [hit(2500, "next class")], "homework": [hit(2400, "homework")],
        "parent_talk": [hit(s, "") for s in (2600, 2700, 2800, 2900)]})
    r = score(f)
    c = _crit(r, "Conclusion")
    assert c["score"] >= 4
    assert any("discussion with a parent" in e["note"] and e["t"] == "00:42:00" for e in c["evidence"])
    assert _crit(r, "Homework given")["score"] == 5


def test_parent_discussion_with_no_goodbye_is_named():
    f = _features()
    f["transcript"]["evidence"].update({
        "goodbye": [], "recap": [], "parent_talk": [{"t": "00:44:00", "s": s, "phrase": ""} for s in (2640, 2700, 2800)]})
    c = _crit(score(f), "Conclusion")
    assert c["score"] == 1 and "before the parent discussion" in c["evidence"][0]["note"]
    assert any("discussion with a parent" in e["note"] for e in c["evidence"])


def test_no_goodbye_names_the_stretch_searched():
    f = _features()
    f["transcript"]["evidence"].update({"goodbye": [], "recap": []})
    assert "No goodbye found in the last 10 min" in _crit(score(f), "Conclusion")["evidence"][0]["note"]


# ---------------------------------------------------------------- wording

def test_headline_is_the_strongest_evidence_and_times_are_in_minutes():
    r = score(_features())
    assert _crit(r, "Introduction and rapport")["evidence"][0]["note"].startswith("Rapport question")
    assert "Teaching began about 2 min after" in _crit(r, "Introduction and rapport")["evidence"][-1]["note"]
    camera = next(g for g in r["gates"] if g["name"] == "Tutor camera on throughout")
    assert camera["evidence"] == ("Tutor seen in 50% of sampled frames; the rest showed a child or a shared screen. "
                                  "Longest stretch without the tutor: 2 min, from 00:20:10.")
    f = _features()
    f["children"].update({"child_seconds_h1": 420, "child_seconds_h2": 540})
    assert score(f)["children"]["trend"].startswith("Children spoke for about 7 min in the first half and 9 min in the second")


# ---------------------------------------------------------------- one-to-one

def _one_to_one(reliability: str = PLATFORM) -> dict:
    f = _features()
    f["meta"]["speaker_source"] = "platform transcript" if reliability == PLATFORM else "audio"
    f["children"].update({"reliability": reliability, "distinct_speakers": 2, "child_seconds_h1": 300, "child_seconds_h2": 320,
                          "turn_distribution": [{"speaker": "Child 1", "turns": 95, "seconds": 600},
                                                {"speaker": "Child 2", "turns": 5, "seconds": 40}]})
    return score(f)


def test_one_child_with_nearly_all_turns_is_a_one_to_one_class():
    kids = _one_to_one()["children"]
    assert kids["class_type"] == "one_to_one"
    assert [d["speaker"] for d in kids["turn_distribution"]] == ["Child 1", "Other speaker"]
    assert "Balance of turns" not in [c["name"] for c in kids["criteria"]]
    assert kids["trend"].startswith("The child spoke for about 5 min")
    assert _one_to_one("estimate")["children"]["class_type"] == "group"   # the estimate from sound cannot tell


def _page(result: dict) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["result"] = result
    return at.run()


def _text(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown)


def test_page_for_a_one_to_one_class():
    at = _page(_one_to_one())
    text = _text(at)
    assert not at.exception
    assert "One-to-one class" in text and "Other speaker" in text
    assert "of turns to the top two" not in text and "Who got to talk" not in text and "Balance of turns" not in text
    assert "From platform transcript" not in text
    assert "speakers from the platform transcript" in text
    assert [b.label for b in at.button if b.key == "assess_another"] == ["Assess another recording"]
    assert report.to_pdf(_one_to_one())[:4] == b"%PDF"


def test_page_for_a_group_class():
    result = sample_result()
    at = _page(result)
    text = _text(at)
    assert not at.exception
    assert "of turns to the top two" in text and "Who got to talk" in text and "One-to-one class" not in text
    assert "<br>Estimate" not in text
    assert "about 7 min in the first half and 8 min in the second" in text
    assert all(not e.proto.expanded for e in at.expander)


# ---------------------------------------------------------------- tiny voices in the estimate from sound

def _with_tiny_voices(reliability: str = "estimate") -> dict:
    f = _features()
    f["children"].update({"reliability": reliability, "distinct_speakers": 4, "top_two_turn_share": 0.98,
                          "turn_distribution": [{"speaker": "CHILD_1", "turns": 263, "seconds": 705},
                                                {"speaker": "CHILD_2", "turns": 3, "seconds": 5},
                                                {"speaker": "CHILD_3", "turns": 3, "seconds": 3},
                                                {"speaker": "CHILD_4", "turns": 3, "seconds": 2}]})
    return score(f)["children"]


def test_a_tiny_voice_in_the_estimate_from_sound_is_not_counted_as_a_child():
    kids = _with_tiny_voices()
    assert kids["distinct_speakers"] == 1 and kids["top_two_turn_share"] is None
    assert [d["speaker"] for d in kids["turn_distribution"]] == ["CHILD_1", "Other speaker 1", "Other speaker 2", "Other speaker 3"]
    balance = next(c for c in kids["criteria"] if c["name"] == "Balance of turns")
    assert "One child's voice" in balance["evidence"][0]["note"]


def test_a_quiet_child_with_real_talk_time_is_still_a_child():
    f = _features()
    f["children"].update({"reliability": "estimate", "distinct_speakers": 2,
                          "turn_distribution": [{"speaker": "CHILD_1", "turns": 200, "seconds": 600},
                                                {"speaker": "CHILD_2", "turns": 3, "seconds": 40}]})
    kids = score(f)["children"]
    assert kids["distinct_speakers"] == 2 and [d["speaker"] for d in kids["turn_distribution"]] == ["CHILD_1", "CHILD_2"]
