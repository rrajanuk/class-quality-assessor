import json

from src import explain


def _segs():
    return [{"start": i * 20.0, "end": i * 20.0 + 15,
             "text": f"Zorblat, line {i}?" if i % 7 == 0 else f"line {i}."} for i in range(80)]


def _result():
    return {"grade": "Good", "tutor": {"score": 20, "max": 30, "criteria": []},
            "children": {"score": 10, "max": 20}, "gates": [], "meta": {"duration_s": 1600}}


def test_excerpts_are_capped_and_cover_open_and_close():
    ex = explain.select_excerpts(_segs(), 1600)
    labels = [e["label"] for e in ex]
    assert labels[0] == "opening" and "closing" in labels
    assert sum(len(line) + 1 for e in ex for _, line in e["lines"]) <= explain.MAX_CHARS


def _good_reply():
    return {
        "summary": "ok", "strengths": ["warm start at 00:00:00"],
        "coaching_points": [{"t": "00:00:00", "what_happened": "a", "try_instead": "b"},
                            {"t": "09:59:59", "what_happened": "invented", "try_instead": "x"}],
        "reviewer_note": "n",
        "judgements": {
            "intro_rapport": {"score": 4, "evidence": [{"t": "00:00:00", "note": "greeted"}, {"t": "09:59:59", "note": "made up"}]},
            "conclusion": {"score": 5, "evidence": [{"t": "09:59:59", "note": "made up"}]},
            "energy_warmth": {"score": 9, "evidence": [{"t": "00:00:00", "note": "x"}]},
            "bogus": {"score": 3, "evidence": [{"t": "00:00:00", "note": "x"}]}}}


def test_review_redacts_validates_and_drops_invented_timestamps(monkeypatch):
    sent = {}

    def fake(system, user, api_key, model=explain.MODEL):
        sent["user"] = user
        return _good_reply()

    monkeypatch.setattr(explain, "_call_provider", fake)
    out = explain.review(_result(), _segs(), "key")
    assert "zorblat" not in sent["user"].lower()
    assert [p["t"] for p in out["coaching_points"]] == ["00:00:00"]
    assert out["excerpts_sent"] >= 2
    assert out["judgements"] == {"intro_rapport": {"score": 4, "evidence": [{"t": "00:00:00", "note": "greeted"}]}}


def test_prompt_carries_no_grade_or_rule_scores():
    result = _result()
    result["tutor"]["criteria"] = [{"name": "Introduction", "score": 4, "max": 5}]
    result["gates"] = [{"name": "Camera on", "passed": True, "status": "pass", "evidence": "on for 100% of frames", "t": "00:00:05"}]
    prompt = explain.build_prompt(result, explain.select_excerpts(_segs(), 1600))
    assert "Good" not in prompt.split("EXCERPT")[0] and "tutor_score" not in prompt and "grade" not in prompt.lower().split("excerpt")[0]
    assert "on for 100% of frames" in prompt and "Introduction" not in prompt


def test_retry_once_on_unreadable_reply_then_succeed(monkeypatch):
    replies = [explain._Unreadable("empty"), _good_reply()]

    def fake(system, user, api_key, model=explain.MODEL):
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(explain, "_call_provider", fake)
    assert explain.review(_result(), _segs(), "key")["judgements"]
    assert replies == []


def test_two_unreadable_replies_fail_plainly(monkeypatch):
    calls = []

    def fake(system, user, api_key, model=explain.MODEL):
        calls.append(1)
        return {"summary": "no judgements"}

    monkeypatch.setattr(explain, "_call_provider", fake)
    try:
        explain.review(_result(), _segs(), "key")
        assert False, "should have raised"
    except explain.LLMUnavailable as e:
        assert "unreadable" in str(e)
    assert len(calls) == 2


def test_every_judged_criterion_has_an_anchor_and_the_schema_lists_it():
    assert set(explain.ANCHORS) == set(explain.JUDGED)
    props = explain.REVIEW_TOOL["input_schema"]["properties"]["judgements"]["properties"]
    assert set(props) == set(explain.JUDGED)
    assert all(f"{k}:" in explain.SYSTEM for k in explain.JUDGED)


def test_not_applicable_is_kept_without_a_score(monkeypatch):
    reply = _good_reply()
    reply["judgements"]["new_joiner_welcome"] = {"not_applicable": True, "reason": "no new joiner present"}

    monkeypatch.setattr(explain, "_call_provider", lambda *a, **k: reply)
    out = explain.review(_result(), _segs(), "key")
    assert out["judgements"]["new_joiner_welcome"] == {"score": "not_applicable", "evidence": [], "note": "no new joiner present"}
    assert "cannot hear" in explain.SYSTEM and "not_applicable" in explain.SYSTEM
