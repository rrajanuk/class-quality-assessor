"""Platform transcript (.vtt): roles, the children's numbers, and no speaker name getting through."""
import io
import json

import pytest

from src import ingest, report
from src.vtt import TUTOR, anonymise, looks_like_vtt, parse_text, relabel, roles, speaker_summary

# Made-up labels: no real tutor or child is named here.
NAMES = ("Zorblat", "Quince", "Mirabel", "Pix", "Tavo")
VTT = """WEBVTT

1
00:00:01.000 --> 00:00:21.000
Zorblat Quince: Hello everyone, how are you? Mirabel, can you hear me?

2
00:00:22.000 --> 00:00:25.000
Mirabel Pix: Yes, I can hear you.

3
00:00:30.000 --> 00:00:50.000
Zorblat Quince: Good. Tavo, what did we learn last class?

4
00:00:51.000 --> 00:00:53.000
<v Tavo>Colours!</v>

5
00:01:10.000 --> 00:01:16.000
Mirabel Pix: Tavo said colours, and shapes too.
"""


def test_tutor_is_the_label_with_most_talk_time():
    segs = parse_text(VTT)
    assert len(segs) == 5
    assert roles(segs) == {"Zorblat Quince": TUTOR, "Mirabel Pix": "Child 1", "Tavo": "Child 2"}


def test_children_numbers_come_from_the_labels():
    sp = speaker_summary(relabel(parse_text(VTT)))
    assert sp["reliability"] == "from platform transcript"
    assert sp["distinct_speakers"] == 2
    assert [d["speaker"] for d in sp["turn_distribution"]] == ["Child 1", "Child 2"]
    assert sp["turn_distribution"][0]["turns"] == 2
    assert 0 < sp["talk_share"] < 0.5


def test_no_speaker_name_survives():
    segs = parse_text(VTT)
    shown = json.dumps({"summary": speaker_summary(relabel(segs)), "to_ai": anonymise(segs)})
    assert not [n for n in NAMES if n.lower() in shown.lower()]
    assert "Child 1, can you hear me" in shown


def test_no_speaker_name_in_the_result_or_the_reports():
    from src.rubric import score
    from tests.test_rubric import _features
    f = _features()
    sp = speaker_summary(relabel(parse_text(VTT)))
    f["children"].update({k: sp[k] for k in ("talk_share", "distinct_speakers", "turn_distribution",
                                             "child_turns", "reliability")})
    r = score(f)
    assert r["children"]["reliability"] == "from platform transcript"
    assert "from platform transcript" in r["summary"] and "(estimate)" not in r["summary"]
    out = report.to_json(r)
    out = out if isinstance(out, str) else out.decode()
    assert not [n for n in NAMES if n.lower() in out.lower()]
    assert report.to_pdf(r)[:4] == b"%PDF"


def test_transcript_is_saved_with_the_recording_and_deleted_with_it(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "INCOMING", tmp_path)
    folder = tmp_path / "job"
    folder.mkdir()
    video = folder / "class.mp4"
    video.write_bytes(b"x")
    ing = ingest.Ingested(path=video, folder=folder, cache_key="none")
    ingest.attach_transcript(ing, io.BytesIO(VTT.encode()))
    assert ing.transcript.exists() and ing.transcript.parent == folder
    ing.cleanup()
    assert not folder.exists()


def test_a_file_that_is_not_a_transcript_gets_a_plain_message(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "INCOMING", tmp_path)
    folder = tmp_path / "job"
    folder.mkdir()
    video = folder / "class.mp4"
    video.write_bytes(b"x")
    ing = ingest.Ingested(path=video, folder=folder, cache_key="none")
    assert not looks_like_vtt("just some notes")
    with pytest.raises(ingest.IngestError) as e:
        ingest.attach_transcript(ing, io.BytesIO(b"just some notes"))
    assert str(e.value) == ingest.MSG_NOT_VTT
    assert not folder.exists()


def test_label_names_are_removed_from_the_excerpts_the_ai_reads(tmp_path, monkeypatch):
    from src import pipeline, transcribe
    heard = [{"start": 1.0, "end": 4.0, "text": "Hello Mirabel, hello Tavo, shall we start?"}]
    monkeypatch.setattr(transcribe, "transcribe", lambda *a, **k: {"segments": heard})
    vtt = tmp_path / "t.vtt"
    vtt.write_text(VTT, encoding="utf-8")
    text = json.dumps(pipeline._segments(tmp_path / "class.mp4", tmp_path, vtt))
    assert not [n for n in NAMES if n.lower() in text.lower()]
    assert "shall we start" in text
