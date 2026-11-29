from src import pipeline, rubric
from tests.sample import sample_result

AI = {"summary": "s", "reviewer_note": "n", "strengths": [], "coaching_points": [], "excerpts_sent": 2,
      "judgements": {"intro_rapport": {"score": 4, "evidence": [{"t": "00:00:12", "note": "x"}]}}}


def test_ai_is_a_second_opinion_unless_the_flag_is_on(monkeypatch):
    def fake_apply(result, judgements):
        return {**result, "grade": "Excellent"}
    monkeypatch.setattr(rubric, "apply_judgements", fake_apply, raising=False)
    base = sample_result() | {"meta": {"duration_s": 1, "layers_used": ["local", "rubric"]}}
    monkeypatch.setattr(rubric, "ai_affects_grade", lambda: False, raising=False)
    out = pipeline._apply_ai(dict(base), AI)
    assert out["meta"]["grade_basis"] == "rules (AI second opinion shown)"
    assert out["meta"]["layers_used"][-1] == "llm" and out["reviewer_note"] == "n"
    monkeypatch.setattr(rubric, "ai_affects_grade", lambda: True, raising=False)
    assert pipeline._apply_ai(dict(base), AI)["meta"]["grade_basis"] == "rules + AI judgement"


def test_not_applicable_is_recorded_by_criterion_name(monkeypatch):
    monkeypatch.setattr(rubric, "apply_judgements", lambda r, j: r, raising=False)
    ai = AI | {"judgements": {"new_joiner_welcome": {"score": "not_applicable", "evidence": [], "note": "no new joiner"}}}
    out = pipeline._apply_ai(sample_result() | {"meta": {"duration_s": 1, "layers_used": ["local", "rubric"]}}, ai)
    assert list(out["meta"]["ai_not_applicable"].values()) == ["no new joiner"]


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
