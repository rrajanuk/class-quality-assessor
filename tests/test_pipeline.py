from src import pipeline, rubric
from tests.sample import sample_result

AI = {"summary": "s", "reviewer_note": "n", "strengths": [], "coaching_points": [], "excerpts_sent": 2,
      "judgements": {"intro_rapport": {"score": 4, "evidence": [{"t": "00:00:12", "note": "x"}]}}}


def test_judgements_feed_grade_when_rubric_supports_it(monkeypatch):
    def fake_apply(result, judgements):
        return {**result, "grade": "Excellent"}
    monkeypatch.setattr(rubric, "apply_judgements", fake_apply, raising=False)
    out = pipeline._apply_ai(sample_result() | {"meta": {"duration_s": 1, "layers_used": ["local", "rubric"]}}, AI)
    assert out["grade"] == "Excellent" and out["meta"]["grade_basis"] == "rules + AI judgement"
    assert out["meta"]["layers_used"][-1] == "llm" and out["reviewer_note"] == "n"


def test_rules_only_when_apply_missing_or_failing(monkeypatch):
    base = sample_result() | {"meta": {"duration_s": 1, "layers_used": ["local", "rubric"]}}
    monkeypatch.delattr(rubric, "apply_judgements", raising=False)
    assert pipeline._apply_ai(dict(base), AI)["meta"]["grade_basis"] == "rules only"

    def boom(result, judgements):
        raise ValueError("x")
    monkeypatch.setattr(rubric, "apply_judgements", boom, raising=False)
    out = pipeline._apply_ai(dict(base), AI)
    assert out["grade"] == base["grade"] and out["meta"]["grade_basis"] == "rules only"


def test_no_key_leaves_rules_only(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    base = sample_result()
    out = pipeline._ai_layer(base, [], "", lambda *a: None)
    assert out is base and out["meta"]["ai_status"] == "no_key"
