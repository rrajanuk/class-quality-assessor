from src import report
from tests.sample import sample_result


def test_pdf_and_json_with_odd_characters():
    r = sample_result()
    r["reviewer_note"] = "Warm \u201cstart\u201d \u2014 \u0b95\u0bb2\u0bcd"
    pdf = report.to_pdf(r)
    assert pdf[:4] == b"%PDF" and len(pdf) > 1000
    assert '"grade": "Good"' in report.to_json(r)


def test_gate_status_counts_only_passes():
    from src import report
    gates = [{"status": "pass", "passed": True}, {"status": "warning", "passed": True},
             {"status": "not_judged", "passed": True}, {"status": "fail", "passed": False}, {"passed": True}]
    assert report.gates_passed(gates) == 2  # the last has no status: falls back to the boolean


def test_ai_second_opinion_lines():
    from src import report
    c = {"name": "Conclusion", "score": 3, "max": 5, "ai_score": 4, "ai_evidence": [{"t": "00:50:00", "note": "recap"}]}
    assert report.ai_opinion(c, {})[0] == "AI second opinion: 4/5 (from transcript only)"
    assert "not applicable" in report.ai_opinion({"name": "New joiners introduced", "max": 5},
                                                 {"ai_not_applicable": {"New joiners introduced": "none present"}})[0]
    assert report.ai_opinion({"name": "Homework given", "max": 5}, {}) == ("", [])
    r = {"grade": "Good", "meta": {"ai_view": {"grade": "Average", "differs": True}}}
    assert report.ai_view_line(r) == ("The AI's reading of the transcript suggests Average; "
                                      "the grade above is based on measured evidence.")
    assert report.ai_view_line({"grade": "Good", "meta": {"ai_view": {"grade": "Good"}}}) == ""
