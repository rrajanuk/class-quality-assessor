from src import pipeline, report


def test_pdf_and_json_with_odd_characters():
    r = pipeline._stub_assessment()
    r["meta"]["stub"] = True
    r["reviewer_note"] = "Warm \u201cstart\u201d \u2014 \u0b95\u0bb2\u0bcd"
    pdf = report.to_pdf(r)
    assert pdf[:4] == b"%PDF" and len(pdf) > 1000
    assert '"grade": "Good"' in report.to_json(r)
