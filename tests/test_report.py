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


def _pdf_text(pdf: bytes) -> str:
    import re
    import zlib
    streams = re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.S)
    return b"\n".join(zlib.decompress(s) for s in streams if s[:1] == b"x").decode("latin-1")


def test_pdf_has_every_part_of_the_page_and_a_footer_on_each_page():
    r = sample_result()
    text = _pdf_text(report.to_pdf(r))
    for part in ("Class quality assessment", "Compliance", "Tutor delivery", "Children's experience",
                 "Who got to talk", "Three things to coach next", "REVIEWER NOTE", report.PRIVACY, report.FOOTER):
        assert part in text, part
    for g in r["gates"]:
        assert g["name"] in text and report.STATUS_LABEL[report.gate_status(g)] in text  # status in words, not colour alone
    pages = text.count("Page ")
    assert pages >= 2 and text.count(report.APP_NAME) == pages and text.count("Generated ") == pages


def test_pdf_copes_with_long_text_markup_and_missing_parts():
    r = sample_result()
    r["summary"] = "<script>alert(1)</script> **x** " + "word " * 400
    r["reviewer_note"] = ""
    r["coaching_points"] = []
    r["children"]["turn_distribution"] = []
    for g, status in zip(r["gates"], ("pass", "fail", "warning", "not_judged")):
        g["status"] = status
        g.pop("t", None)
    text = _pdf_text(report.to_pdf(r))
    assert r"<script>alert\(1\)</script>" in text and report.NO_NOTE[:40] in text


def test_pdf_shows_the_breakdown_only_where_the_page_does():
    r = sample_result()
    assert "Who got to talk" in _pdf_text(report.to_pdf(r))
    r["children"]["reliability"] = "low"
    text = _pdf_text(report.to_pdf(r))
    assert "Who got to talk" not in text and report.LOW_NOTE in text
    r["children"].update({"reliability": "estimate", "distinct_speakers": 1})
    text = _pdf_text(report.to_pdf(r))
    assert "Who got to talk" not in text and "One child's voice was picked out" in text
