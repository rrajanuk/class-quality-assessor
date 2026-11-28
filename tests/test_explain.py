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


def test_review_redacts_validates_and_drops_invented_timestamps(monkeypatch):
    sent = {}

    def fake(system, user, api_key, model=explain.MODEL):
        sent["user"] = user
        return "```json\n" + json.dumps({
            "summary": "ok", "strengths": ["warm start at 00:00:00"],
            "coaching_points": [{"t": "00:00:00", "what_happened": "a", "try_instead": "b"},
                                {"t": "09:59:59", "what_happened": "invented", "try_instead": "x"}],
            "reviewer_note": "n",
            "judgements": {
                "intro_rapport": {"score": 4, "evidence": [{"t": "00:00:00", "note": "greeted"}, {"t": "09:59:59", "note": "made up"}]},
                "conclusion": {"score": 5, "evidence": [{"t": "09:59:59", "note": "made up"}]},
                "energy_warmth": {"score": 9, "evidence": [{"t": "00:00:00", "note": "x"}]},
                "bogus": {"score": 3, "evidence": [{"t": "00:00:00", "note": "x"}]}}}) + "\n```"

    monkeypatch.setattr(explain, "_call_provider", fake)
    out = explain.review(_result(), _segs(), "key")
    assert "zorblat" not in sent["user"].lower()
    assert [p["t"] for p in out["coaching_points"]] == ["00:00:00"]
    assert out["excerpts_sent"] >= 2
    assert out["judgements"] == {"intro_rapport": {"score": 4, "evidence": [{"t": "00:00:00", "note": "greeted"}]}}
