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
