"""Upload plus platform transcript, end to end, and two runs of the same recording at once."""
import io
import subprocess
import threading

import imageio_ffmpeg
import pytest

from src import ingest, pipeline
from tests.test_vtt import NAMES, VTT

@pytest.fixture(scope="module")
def clip(tmp_path_factory) -> bytes:
    """A 90 second synthetic recording (test pattern and a tone): no class data."""
    out = tmp_path_factory.mktemp("clip") / "clip.mp4"
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=5",
                    "-f", "lavfi", "-i", "sine=frequency=220", "-t", "90", "-pix_fmt", "yuv420p", str(out)],
                   check=True)
    return out.read_bytes()


def _ingest(clip: bytes) -> ingest.Ingested:
    ing = ingest.from_upload("class.mp4", io.BytesIO(clip))
    ingest.attach_transcript(ing, io.BytesIO(VTT.encode()))
    return ing


def test_upload_with_transcript_runs_end_to_end_and_leaves_nothing(clip, tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "INCOMING", tmp_path)
    ing = _ingest(clip)
    steps = []
    result = pipeline.assess(ing, progress=lambda step, state, detail="": steps.append((step, state)))
    assert "error" not in result, result
    assert result["grade"] in ("Poor", "Average", "Good", "Excellent")
    assert result["children"]["reliability"] == "from platform transcript"
    assert ("transcript", "done") in steps and ("score", "done") in steps
    assert not [n for n in NAMES if n.lower() in str(result).lower()]
    assert list(tmp_path.iterdir()) == []


def test_two_runs_of_the_same_recording_do_not_delete_each_others_files(clip, tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "INCOMING", tmp_path)
    first, second = _ingest(clip), _ingest(clip)
    assert first.work_dir != second.work_dir
    out = {}
    started = threading.Event()

    def progress(step, state, detail=""):
        if step == "transcript":
            started.set()

    worker = threading.Thread(target=lambda: out.update(a=pipeline.assess(first, progress=progress)))
    worker.start()
    started.wait(120)                     # the first run is now partway through
    out["b"] = pipeline.assess(second)    # the second starts, and one of them finishes first
    worker.join()
    assert "error" not in out["a"], out["a"]
    assert "error" not in out["b"], out["b"]
    assert list(tmp_path.iterdir()) == []


def test_a_failed_run_says_so_in_plain_words_and_cleans_up(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ingest, "INCOMING", tmp_path)
    folder = tmp_path / "job"
    folder.mkdir()
    broken = folder / "recording.mp4"
    broken.write_bytes(b"not a video")
    result = pipeline.assess(ingest.Ingested(path=broken, folder=folder))
    assert "Error" not in result["error"] and "Traceback" not in result["error"]
    assert "FAILED in analysis" in capsys.readouterr().out   # the traceback goes to the server log
    assert not folder.exists()
