import io

import pytest

from src import ingest

FORM = ('<html><form id="download-form" action="https://drive.usercontent.google.com/download" method="get">'
        '<input type="hidden" name="id" value="abc"><input type="hidden" name="confirm" value="t">'
        '<input type="hidden" name="uuid" value="u&amp;1"></form></html>')


def test_drive_ids():
    assert ingest.drive_file_id("https://drive.google.com/file/d/1AbCdEfGhIjKlM/view?usp=sharing") == "1AbCdEfGhIjKlM"
    assert ingest.drive_file_id("https://drive.google.com/open?id=1AbCdEfGhIjKlM") == "1AbCdEfGhIjKlM"
    assert ingest.drive_file_id("https://drive.google.com/drive/folders/x") == ""
    assert ingest.drive_file_id("https://example.com/a.mp4") is None


def test_drive_form_parsed_not_hardcoded():
    action, fields = ingest._drive_form(FORM)
    assert action.startswith("https://drive.usercontent.google.com/")
    assert fields == {"id": "abc", "confirm": "t", "uuid": "u&1"}
    assert ingest._drive_form("<html>Sign in</html>") is None


def test_upload_rejects_non_video_and_cleans_up(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "INCOMING", tmp_path / "incoming")
    with pytest.raises(ingest.IngestError):
        ingest.from_upload("notes.txt", io.BytesIO(b"hi"))
    with pytest.raises(ingest.IngestError):  # html renamed to .mp4
        ingest.from_upload("a.mp4", io.BytesIO(b"<html>sign in</html>"))
    assert not any((tmp_path / "incoming").glob("*"))
    got = ingest.from_upload("a.mp4", io.BytesIO(_clip(tmp_path).read_bytes()))
    assert got.path.exists()
    got.cleanup()
    assert not got.path.exists()


def _clip(tmp_path):
    """Two seconds of a test pattern: a real video file with no class data."""
    import subprocess

    import imageio_ffmpeg
    clip = tmp_path / "t.mp4"
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=d=2:s=64x64:r=5",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    return clip


def test_probe_duration_and_estimate(tmp_path):
    clip = _clip(tmp_path)
    assert 1.5 < ingest.probe_duration(clip) < 2.6
    assert ingest.probe_duration(tmp_path / "missing.mp4") is None
    assert "55 min long" in ingest.estimate_message(55 * 60) and "15 min" in ingest.estimate_message(55 * 60)
