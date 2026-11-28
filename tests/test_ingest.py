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
    got = ingest.from_upload("a.mp4", io.BytesIO(b"\x00\x00\x00\x18ftypmp42" + b"0" * 100))
    assert got.path.exists()
    got.cleanup()
    assert not got.path.exists()
