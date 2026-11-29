"""The run guard, progress, clean-up of leftovers, and the page while a run is in flight."""
import os
import threading
import time

import pytest
from streamlit.testing.v1 import AppTest

from src import ingest, jobs, pipeline, usage
from src.example import sample_result

APP = os.path.join(os.path.dirname(__file__), "..", "app.py")


@pytest.fixture
def fake_run(tmp_path, monkeypatch):
    """A link 'download' and an analysis that waits until the test lets it finish."""
    monkeypatch.setattr(ingest, "INCOMING", tmp_path)
    gate, calls = threading.Event(), []

    def from_link(url, progress=None):
        folder = tmp_path / f"job{len(calls)}"
        folder.mkdir()
        video = folder / "recording.mp4"
        video.write_bytes(b"x")
        return ingest.Ingested(path=video, folder=folder)

    def assess(ing, *, use_llm=False, api_key="", progress=None):
        calls.append(ing)
        try:
            progress("audio", "done", "")
            progress("transcript", "running", "40%")
            gate.wait(30)
            if calls[0] is ing and getattr(gate, "fail", False):
                return {"error": "The recording could not be analysed. Try again, or try another file or format."}
            return sample_result()
        finally:
            ing.cleanup()

    monkeypatch.setattr(ingest, "from_link", from_link)
    monkeypatch.setattr(ingest, "probe_duration", lambda path: 600.0)
    monkeypatch.setattr(pipeline, "assess", assess)
    yield gate, calls
    gate.set()


def _wait(job: jobs.Job, seconds: float = 10) -> None:
    end = time.time() + seconds
    while not job.finished and time.time() < end:
        time.sleep(0.02)
    assert job.finished


def _wait_for_calls(calls: list, seconds: float = 10) -> None:
    end = time.time() + seconds
    while not calls and time.time() < end:
        time.sleep(0.02)
    assert calls


def test_a_second_start_in_the_same_session_returns_the_run_in_flight(fake_run):
    gate, calls = fake_run
    session: dict = {}
    first = jobs.start_once(session, link="https://example.com/a.mp4")
    second = jobs.start_once(session, link="https://example.com/a.mp4")
    assert second is first
    _wait_for_calls(calls)
    snap = first.snapshot()
    assert not snap["finished"]
    row = next(r for r in snap["rows"] if r["key"] == "transcript")
    assert row["state"] == "running" and row["left"] is not None
    assert 0 < snap["overall"] < 1
    gate.set()
    _wait(first)
    assert len(calls) == 1 and first.result["grade"]
    assert jobs.get(first.id) is first               # a reloaded page can find it again
    third = jobs.start_once(session, link="https://example.com/b.mp4")
    assert third is not first                        # a finished run does not block the next
    _wait(third)


def test_a_failed_run_names_the_step_and_keeps_the_message_plain(fake_run):
    gate, calls = fake_run
    gate.fail = True
    gate.set()
    job = jobs.start(link="https://example.com/a.mp4")
    _wait(job)
    snap = job.snapshot()
    assert job.result is None and "could not be analysed" in snap["error"]
    assert [r["key"] for r in snap["rows"] if r["state"] == "failed"] == ["transcript"]
    assert "Error" not in snap["error"]
    assert not calls[0].folder.exists()


def test_a_link_that_cannot_be_used_fails_at_the_first_step(monkeypatch, tmp_path):
    monkeypatch.setattr(ingest, "INCOMING", tmp_path)
    job = jobs.start(link="not a link")
    _wait(job)
    snap = job.snapshot()
    assert snap["error"] == ingest.MSG_BAD_LINK
    assert snap["rows"][0]["state"] == "failed"


def test_sweep_removes_only_old_leftovers(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "INCOMING", tmp_path)
    old, fresh, live = tmp_path / "old", tmp_path / "fresh", tmp_path / "live"
    for folder in (old, fresh, live):
        folder.mkdir()
        (folder / "recording.mp4").write_bytes(b"x")
    three_hours_ago = time.time() - 3 * 3600
    for folder in (old, live):
        os.utime(folder / "recording.mp4", (three_hours_ago, three_hours_ago))
        os.utime(folder, (three_hours_ago, three_hours_ago))
    assert ingest.sweep(keep=(live,)) == 1
    assert not old.exists() and fresh.exists() and live.exists()


def test_transcript_over_the_size_limit_gets_a_plain_message(tmp_path, monkeypatch):
    import io
    monkeypatch.setattr(ingest, "INCOMING", tmp_path)
    monkeypatch.setattr(ingest, "MAX_VTT_BYTES", 10)
    folder = tmp_path / "job"
    folder.mkdir()
    (folder / "recording.mp4").write_bytes(b"x")
    ing = ingest.Ingested(path=folder / "recording.mp4", folder=folder)
    with pytest.raises(ingest.IngestError) as e:
        ingest.attach_transcript(ing, io.BytesIO(b"WEBVTT\n\n" + b"x" * 100))
    assert str(e.value) == ingest.MSG_VTT_TOO_BIG
    assert not folder.exists()


# ---------------------------------------------------------------- the page

def _text(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown)


def _labels(at: AppTest) -> list[str]:
    return [b.label for b in at.button]


def test_page_reruns_and_reloads_attach_to_the_run_instead_of_starting_another(fake_run):
    gate, calls = fake_run
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert "How it works" in _text(at) and "See an example report" in _labels(at)
    next(t for t in at.text_input if t.key == "link").set_value("https://example.com/a.mp4")
    next(b for b in at.button if b.key == "assess").click().run()
    assert not at.exception
    busy = next(b for b in at.button if b.key == "assess_busy")
    assert busy.label == "Assessing..." and busy.disabled
    assert "Assess class" not in _labels(at)                # nothing left to click a second time
    assert "Assessing your class" in _text(at) and "Keep this tab open" in _text(at)
    assert "How it works" not in _text(at) and "See an example report" not in _labels(at)
    _wait_for_calls(calls)

    at.run()                                                # a rerun or reconnect in the same session
    at.run()
    assert "Transcribing speech" in _text(at)

    reloaded = AppTest.from_file(APP, default_timeout=30)   # a reloaded page: a new session, same address
    reloaded.query_params["run"] = at.session_state["job"].id
    reloaded.run()
    assert "Assessing your class" in _text(reloaded) and "Assess class" not in _labels(reloaded)
    assert len(calls) == 1                                  # still one run

    job = at.session_state["job"]
    gate.set()
    _wait(job)
    at.run()
    assert "class='badge'" in _text(at) and "How it works" not in _text(at)
    assert "Assess another recording" in _labels(at) and "Assess class" not in _labels(at)   # one button, no input card
    reloaded.run()
    assert "class='badge'" in _text(reloaded)
    assert len(calls) == 1
    next(b for b in at.button if b.key == "assess_another").click().run()
    assert "How it works" in _text(at) and "Assess class" in _labels(at)
    assert "class='badge'" not in _text(at) and at.session_state["link"] == ""


def test_page_shows_the_failed_step_a_plain_reason_and_one_button(fake_run):
    gate, calls = fake_run
    gate.fail = True
    gate.set()
    at = AppTest.from_file(APP, default_timeout=30).run()
    next(t for t in at.text_input if t.key == "link").set_value("https://example.com/a.mp4")
    next(b for b in at.button if b.key == "assess").click().run()
    _wait(at.session_state["job"])
    at.run()
    text = _text(at)
    assert "The assessment stopped" in text and "this step failed" in text
    assert "could not be analysed" in text and "Error" not in text and "Traceback" not in text
    assert "How it works" not in text
    assert "Assess another recording" in _labels(at) and "Assess class" not in _labels(at)
    next(b for b in at.button if b.key == "assess_another").click().run()
    assert "How it works" in _text(at) and "Assess class" in _labels(at)


def test_page_with_nothing_chosen_says_so(fake_run):
    at = AppTest.from_file(APP, default_timeout=30).run()
    next(b for b in at.button if b.key == "assess").click().run()
    assert "Choose a recording or paste a link first." in _text(at)
    assert "job" not in at.session_state


def test_free_review_count_comes_from_the_setting(monkeypatch):
    monkeypatch.setattr(usage, "LIMIT", 7)
    at = AppTest.from_file(APP, default_timeout=30).run()
    key_button = next(b for b in at.button if "API key" in b.label)
    assert "7 free AI reviews" in key_button.help
