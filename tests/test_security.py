"""Hardening: where a link may go, what a run may use, what reaches the page, and where keys may appear."""
import http.server
import io
import json
import os
import re
import socket
import subprocess
import threading
import time
import tomllib
from pathlib import Path

import imageio_ffmpeg
import pytest
from streamlit.testing.v1 import AppTest

from src import ingest, jobs, pipeline, report, usage
from src.common import RunStopped
from src.example import sample_result
from src.explain import LLMUnavailable
from src.log import MASK, mask_secrets
from src.vtt import anonymise, looks_like_vtt, parse_text

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / "app.py")
KEY = "sk-test-NOTAREALKEY0123456789abcdef"      # made up; shaped like a key
MARKUP = ("</div><script>alert(1)</script><img src=x onerror=alert(2)>\n\n"
          "[click](javascript:alert(3)) <b onmouseover='x'>")


@pytest.fixture(scope="module")
def clip(tmp_path_factory) -> bytes:
    """Two seconds of a test pattern: a real video file with no class data."""
    out = tmp_path_factory.mktemp("clip") / "clip.mp4"
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=d=2:s=64x64:r=5",
                    "-pix_fmt", "yuv420p", str(out)], check=True)
    return out.read_bytes()


def _wait(job: jobs.Job, seconds: float = 15) -> None:
    end = time.time() + seconds
    while not job.finished and time.time() < end:
        time.sleep(0.02)
    assert job.finished


# ---------------------------------------------------------------- links: addresses

@pytest.mark.parametrize("address", [
    "127.0.0.1", "127.8.9.10", "0.0.0.0", "10.0.0.5", "172.16.0.1", "172.17.0.1", "172.18.0.2", "172.31.255.254",
    "192.168.1.1", "169.254.169.254", "169.254.0.7", "100.64.0.1", "198.18.0.1", "192.0.0.8", "224.0.0.1",
    "255.255.255.255", "240.0.0.1",
    "::1", "::", "fe80::1", "fe80::1%eth0", "fc00::1", "fd00:ec2::254", "fec0::1", "ff02::1",
    "::ffff:127.0.0.1", "::ffff:10.0.0.5", "::ffff:169.254.169.254", "::ffff:172.17.0.1",
    "::7f00:1", "64:ff9b::7f00:1", "64:ff9b::a9fe:a9fe", "2002:7f00:1::", "2002:ac11:1::", "2001:db8::1", "2001::1",
    "not-an-address", ""])
def test_addresses_a_link_may_not_reach(address):
    assert not ingest._is_public(address)


@pytest.mark.parametrize("address", ["8.8.8.8", "142.250.72.14", "2606:4700::1111", "::ffff:8.8.8.8"])
def test_public_addresses_are_allowed(address):
    assert ingest._is_public(address)


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/a.mp4", "http://localhost/a.mp4", "http://[::1]/a.mp4", "http://[::ffff:127.0.0.1]/a.mp4",
    "http://10.0.0.5/a.mp4", "http://172.17.0.1/a.mp4", "http://192.168.0.1/a.mp4", "http://[fd00::1]/a.mp4",
    "http://169.254.169.254/latest/meta-data/", "http://[fe80::1]/a.mp4", "http://0.0.0.0/a.mp4"])
def test_links_to_this_machine_or_its_networks_are_refused(url):
    with pytest.raises(ingest.IngestError) as e:
        ingest._checked(url)
    assert str(e.value) == ingest.MSG_BAD_LINK


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://example.com/a.mp4", "gopher://example.com/x", "data:text/plain,hi", "//example.com/a.mp4",
    "http://example.com:8080/a.mp4", "https://example.com:22/a.mp4", "http://example.com:3025/", "http://example.com:99999/",
    "http://user:pass@example.com/a.mp4", "http://user@example.com/a.mp4", "http:///a.mp4", "http://[::1/a.mp4"])
def test_other_schemes_ports_and_logins_are_refused(url, monkeypatch):
    monkeypatch.setattr(ingest, "_resolve", lambda host, port: ["93.184.216.34"])
    with pytest.raises(ingest.IngestError) as e:
        ingest._checked(url)
    assert str(e.value) == ingest.MSG_BAD_LINK


def test_a_name_that_resolves_to_a_private_address_is_refused(monkeypatch):
    answers = {"decimal": ["127.0.0.1"], "mixed.test": ["93.184.216.34", "10.0.0.5"], "six.test": ["2606:4700::1111", "::1"],
               "empty.test": []}
    monkeypatch.setattr(ingest, "_resolve", lambda host, port: answers.get(host, ["93.184.216.34"]))
    for url in ("http://decimal/a.mp4", "https://mixed.test/a.mp4", "https://six.test/a.mp4", "https://empty.test/a.mp4"):
        with pytest.raises(ingest.IngestError):
            ingest._checked(url)
    assert ingest._checked("https://Fine.Test/a.mp4") == ("fine.test", "93.184.216.34")
    assert ingest._checked("http://fine.test:80/a.mp4")[1] == "93.184.216.34"


def test_a_name_that_does_not_resolve_gets_a_plain_message(monkeypatch):
    def fail(host, port):
        raise socket.gaierror("no such host")
    monkeypatch.setattr(ingest, "_resolve", fail)
    with pytest.raises(ingest.IngestError) as e:
        ingest._checked("https://nowhere.test/a.mp4")
    assert str(e.value) == ingest.MSG_UNREACHABLE


def test_a_refused_link_leaves_nothing_behind(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "INCOMING", tmp_path / "incoming")
    for url in ("http://127.0.0.1/a.mp4", "file:///etc/passwd", "http://169.254.169.254/"):
        with pytest.raises(ingest.IngestError):
            ingest.from_link(url)
    assert not any((tmp_path / "incoming").glob("*"))


def test_the_download_session_takes_nothing_from_the_environment():
    session = ingest._session()
    assert session.trust_env is False


# ---------------------------------------------------------------- links: a local server stands in for the internet

class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args):
        pass

    def do_GET(self):
        srv = self.server
        srv.hits.append((self.headers.get("Host", ""), self.path))
        port = srv.server_address[1]
        if self.path == "/video.mp4":
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(srv.clip)))
            self.end_headers()
            self.wfile.write(srv.clip)
        elif self.path == "/to-internal":
            self._redirect(f"http://internal.test:{port}/secret")
        elif self.path == "/to-file":
            self._redirect("file:///etc/passwd")
        elif self.path == "/to-other-port":
            self._redirect("http://public.test:1/video.mp4")
        elif self.path.startswith("/hop/"):
            n = int(self.path.rsplit("/", 1)[1])
            self._redirect(f"/hop/{n - 1}" if n > 0 else "/video.mp4")
        elif self.path == "/huge-length":
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(10 ** 12))
            self.end_headers()
        elif self.path == "/endless":
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.end_headers()
            block = b"\x00\x00\x00\x18ftypmp42" + b"0" * 65524
            try:
                for _ in range(2000):                      # 131 MB if nobody stops it
                    self.wfile.write(block)
                    srv.sent += len(block)
            except OSError:
                pass
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"secret")

    def _redirect(self, target: str) -> None:
        self.send_response(302)
        self.send_header("Location", target)
        self.end_headers()


@pytest.fixture
def web(clip, tmp_path, monkeypatch):
    """public.test and internal.test both live on a local server; only public.test counts as public.
    Neither name exists in DNS, so a download that works proves the checked address was used."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    server.clip, server.hits, server.sent = clip, [], 0
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    lookups = []

    def resolve(host, p):
        lookups.append(host)
        return {"public.test": ["127.0.0.1"], "internal.test": ["10.0.0.9"]}[host]

    monkeypatch.setattr(ingest, "_resolve", resolve)
    monkeypatch.setattr(ingest, "_is_public", lambda a: a == "127.0.0.1")
    monkeypatch.setattr(ingest, "ALLOWED_PORTS", (port,))
    monkeypatch.setattr(ingest, "INCOMING", tmp_path / "incoming")
    server.base, server.lookups, server.incoming = f"http://public.test:{port}", lookups, tmp_path / "incoming"
    yield server
    server.shutdown()
    server.server_close()


def _left_behind(server) -> list:
    return list(server.incoming.glob("*")) if server.incoming.exists() else []


def test_the_connection_goes_to_the_address_that_was_checked(web, monkeypatch):
    asked = []
    real = socket.getaddrinfo

    def spy(host, *args, **kwargs):
        asked.append(host)
        return real(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", spy)
    got = ingest.from_link(f"{web.base}/video.mp4")
    try:
        assert got.path.name == "recording.mp4" and got.path.stat().st_size == len(web.clip)
    finally:
        got.cleanup()
    assert "public.test" not in asked                       # the name was not looked up a second time
    assert web.hits == [(f"public.test:{web.server_address[1]}", "/video.mp4")]   # and the server saw the name


def test_a_host_that_was_not_checked_cannot_be_connected_to(web):
    session = ingest._session()
    with pytest.raises(Exception):
        session.get(f"http://127.0.0.1:{web.server_address[1]}/secret", timeout=5)
    assert web.hits == []


def test_a_redirect_to_a_private_address_is_refused_before_any_request(web):
    with pytest.raises(ingest.IngestError) as e:
        ingest.from_link(f"{web.base}/to-internal")
    assert str(e.value) == ingest.MSG_BAD_LINK
    assert [path for _, path in web.hits] == ["/to-internal"]     # the second request was never sent
    assert web.lookups[-1] == "internal.test"                     # the new host was checked
    assert not _left_behind(web)


@pytest.mark.parametrize("path", ["/to-file", "/to-other-port"])
def test_a_redirect_to_another_scheme_or_port_is_refused(web, path):
    with pytest.raises(ingest.IngestError):
        ingest.from_link(f"{web.base}{path}")
    assert len(web.hits) == 1 and not _left_behind(web)


def test_three_redirects_are_followed_and_four_are_not(web):
    got = ingest.from_link(f"{web.base}/hop/2")               # 3 redirects, then the file
    got.cleanup()
    assert len(web.hits) == 4
    web.hits.clear()
    with pytest.raises(ingest.IngestError) as e:
        ingest.from_link(f"{web.base}/hop/3")                 # 4 redirects
    assert str(e.value) == ingest.MSG_BAD_LINK
    assert len(web.hits) == 4 and not _left_behind(web)       # the fifth request was never sent


def test_a_file_over_the_cap_is_refused_from_its_declared_size(web):
    with pytest.raises(ingest.IngestError) as e:
        ingest.from_link(f"{web.base}/huge-length")
    assert str(e.value) == ingest.MSG_LINK_TOO_BIG and not _left_behind(web)


def test_a_download_stops_as_soon_as_it_passes_the_cap(web, monkeypatch):
    monkeypatch.setattr(ingest, "MAX_LINK_BYTES", 2 * 1024 * 1024)
    monkeypatch.setattr(ingest, "CHUNK", 64 * 1024)
    with pytest.raises(ingest.IngestError) as e:
        ingest.from_link(f"{web.base}/endless")
    assert str(e.value) == ingest.MSG_LINK_TOO_BIG and not _left_behind(web)
    time.sleep(0.3)
    assert web.sent < 60 * 1024 * 1024                        # the server was cut off, far short of its 131 MB


def test_a_download_past_its_time_limit_is_stopped(web, monkeypatch):
    monkeypatch.setattr(ingest, "DOWNLOAD_LIMIT_S", -1)
    with pytest.raises(ingest.IngestError) as e:
        ingest.from_link(f"{web.base}/video.mp4")
    assert str(e.value) == ingest.MSG_SLOW and not _left_behind(web)


def test_the_caps_and_timeouts_are_the_agreed_ones():
    assert ingest.MAX_LINK_MB == 600 and ingest.MAX_REDIRECTS == 3 and ingest.ALLOWED_PORTS == (80, 443)
    assert 0 < ingest.CONNECT_TIMEOUT_S <= 15 and 0 < ingest.READ_TIMEOUT_S <= 60 and 0 < ingest.DOWNLOAD_LIMIT_S <= 30 * 60


# ---------------------------------------------------------------- uploads judged by content

def test_an_upload_is_judged_by_its_content_not_its_name(clip, tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "INCOMING", tmp_path / "incoming")
    fakes = [b"<html><script>alert(1)</script></html>", b"MZ\x90\x00" + b"\x00" * 200, b"#!/bin/sh\nrm -rf /\n", b"",
             b"\x00\x00\x00\x18ftypmp42" + b"0" * 500,       # says mp4 in its first bytes, holds no video
             b"WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nhi\n"]
    for data in fakes:
        with pytest.raises(ingest.IngestError) as e:
            ingest.from_upload("class.mp4", io.BytesIO(data))
        assert str(e.value) == ingest.MSG_NOT_VIDEO
    assert not any((tmp_path / "incoming").glob("*"))
    for name in ("notes.txt", "../../outside.mp4", "..\\..\\outside.mp4", "a<script>.mp4", "x.mp4\x00.sh", ""):
        got = ingest.from_upload(name, io.BytesIO(clip))     # a real video under any name
        assert got.path.name == "recording.mp4" and got.path.parent == got.folder
        assert got.folder.parent == tmp_path / "incoming"
        got.cleanup()
    assert not (tmp_path / "outside.mp4").exists()


def test_a_transcript_file_is_judged_by_its_content():
    good = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nA: hello\n"
    assert looks_like_vtt(good) and looks_like_vtt("﻿" + good)
    assert not looks_like_vtt("00:00:01.000 --> 00:00:02.000\nno header\n")
    assert not looks_like_vtt("WEBVTT\n\nno timings here\n")
    assert not looks_like_vtt("WEBVTT\x00\n\n00:00:01.000 --> 00:00:02.000\nbinary\n")
    assert not looks_like_vtt("<html>WEBVTT 00:00:01.000 --> 00:00:02.000</html>")


def test_the_decoder_may_open_only_the_local_file():
    extract = (ROOT / "src" / "extract.py").read_text(encoding="utf-8")
    assert extract.count("protocol_whitelist") >= 2 and "timeout=FFMPEG_TIMEOUT_S" in extract
    assert (ROOT / "src" / "ingest.py").read_text(encoding="utf-8").count('"-protocol_whitelist", "file"') == 2


# ---------------------------------------------------------------- overload

@pytest.fixture
def slow_run(tmp_path, monkeypatch):
    """A 'download' and an analysis that waits until the test lets it finish."""
    monkeypatch.setattr(ingest, "INCOMING", tmp_path)
    gate, calls, peak = threading.Event(), [], [0, 0]

    def from_link(url, progress=None):
        folder = tmp_path / f"job{time.monotonic_ns()}"
        folder.mkdir()
        (folder / "recording.mp4").write_bytes(b"x")
        return ingest.Ingested(path=folder / "recording.mp4", folder=folder)

    def assess(ing, *, use_llm=False, api_key="", progress=None):
        calls.append(ing)
        peak[0] += 1
        peak[1] = max(peak[1], peak[0])
        try:
            progress("audio", "done", "")
            gate.wait(30)
            return sample_result()
        finally:
            peak[0] -= 1
            ing.cleanup()

    monkeypatch.setattr(ingest, "from_link", from_link)
    monkeypatch.setattr(ingest, "probe_duration", lambda path: 600.0)
    monkeypatch.setattr(pipeline, "assess", assess)
    yield gate, calls, peak
    gate.set()


def test_one_run_at_a_time_a_short_queue_then_a_plain_busy_message(slow_run):
    gate, calls, peak = slow_run
    first = jobs.start(link="https://example.com/a.mp4")
    waiting = [jobs.start(link="https://example.com/b.mp4") for _ in range(jobs.MAX_WAITING)]
    end = time.time() + 10
    while not calls and time.time() < end:
        time.sleep(0.02)
    time.sleep(0.2)
    assert len(calls) == 1                                    # the queued run has not begun
    assert jobs.MSG_WAITING in waiting[0].snapshot()["rows"][0]["detail"]
    with pytest.raises(jobs.Busy) as e:
        jobs.start(link="https://example.com/c.mp4")
    assert str(e.value) == jobs.MSG_BUSY and "few minutes" in jobs.MSG_BUSY
    gate.set()
    for job in (first, *waiting):
        _wait(job)
        assert job.result["grade"]
    assert peak[1] == 1                                       # never two at once
    _wait(jobs.start(link="https://example.com/d.mp4"))       # and the server takes runs again


def test_the_page_shows_the_busy_message_and_keeps_the_form(slow_run, monkeypatch):
    def busy(holder, **kwargs):
        raise jobs.Busy(jobs.MSG_BUSY)
    monkeypatch.setattr(jobs, "start_once", busy)
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.session_state["link"] = "https://example.com/a.mp4"
    next(b for b in at.button if "Assess class" in b.label).click().run()
    assert not at.exception
    assert any(jobs.MSG_BUSY in m.value for m in at.markdown)
    assert any("Assess class" in b.label for b in at.button)


def test_a_run_past_its_time_limit_is_stopped_and_cleaned_up(slow_run, monkeypatch):
    gate, calls, _ = slow_run
    gate.set()
    monkeypatch.setattr(jobs, "RUN_LIMIT_SECONDS", -1)
    job = jobs.start(link="https://example.com/a.mp4")
    _wait(job)
    assert job.result is None and job.snapshot()["error"] == jobs.MSG_TOO_LONG
    assert not calls or not calls[0].folder.exists()
    monkeypatch.setattr(jobs, "RUN_LIMIT_SECONDS", 3600)
    _wait(jobs.start(link="https://example.com/b.mp4"))       # the slot was given back


def test_the_time_limit_is_not_swallowed_as_an_ordinary_error():
    assert not issubclass(RunStopped, Exception)
    job = jobs.Job()
    job.deadline = time.monotonic() - 1
    with pytest.raises(RunStopped):
        job.update("audio", "running", "")


def test_no_run_starts_when_the_disk_is_nearly_full(slow_run, monkeypatch):
    monkeypatch.setattr(ingest, "MIN_FREE_DISK_BYTES", 10 ** 18)
    with pytest.raises(ingest.IngestError) as e:
        jobs.start(link="https://example.com/a.mp4")
    assert str(e.value) == ingest.MSG_NO_SPACE


def test_a_run_whose_turn_comes_with_no_room_for_a_recording_stops_plainly(slow_run, monkeypatch):
    monkeypatch.setattr(ingest, "MIN_FREE_WORK_BYTES", 10 ** 18)
    job = jobs.start(link="https://example.com/a.mp4")
    _wait(job)
    assert job.snapshot()["error"] == ingest.MSG_NO_SPACE


def test_the_disk_floor_is_three_gigabytes():
    source = (ROOT / "src" / "ingest.py").read_text(encoding="utf-8")
    assert "MIN_FREE_DISK_BYTES = 3 * 1024 ** 3" in source


# ---------------------------------------------------------------- output safety

TEXT_KEYS = {"note", "evidence", "summary", "reviewer_note", "what_happened", "try_instead", "speaker", "trend", "t",
             "language_warning", "ai_note", "name"}


def _poison(value, key: str = ""):
    """The sample result with markup added to every piece of text a transcript, a file or the AI can supply."""
    if isinstance(value, dict):
        return {k: _poison(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_poison(v, key) for v in value]
    if isinstance(value, str) and key in TEXT_KEYS | {"strengths"}:
        return value + MARKUP
    return value


def _assert_inert(texts: list[str]) -> None:
    joined = "\n".join(texts)
    assert "alert(1)" in joined                               # the text is shown...
    for raw in ("<script>alert", "<img src=x", "<b onmouseover", "</div><script", "\n\n[click]"):
        assert raw not in joined                              # ...as text, never as markup
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in joined and "onmouseover=&#x27;x&#x27;" in joined


def test_markup_in_a_result_is_shown_as_text_on_the_page_and_in_the_reports():
    result = _poison(sample_result())
    result["meta"].update({"language_warning": "Warning" + MARKUP, "ai_status": "failed", "ai_note": "AI" + MARKUP})
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["result"] = result
    at.run()
    assert not at.exception
    _assert_inert([m.value for m in at.markdown])
    assert report.to_pdf(result)[:4] == b"%PDF"
    assert json.loads(report.to_json(result))["summary"].endswith(MARKUP)   # JSON carries it as plain data


def test_markup_in_a_file_name_or_an_error_is_shown_as_text():
    for finished in (False, True):
        job = jobs.Job(source=f"Uploaded: class{MARKUP}.mp4, 10 MB · transcript: t{MARKUP}.vtt, 1 KB")
        job.update("get", "running", "copied" + MARKUP)
        if finished:
            job.fail("Stopped" + MARKUP)
            job.ended = time.time()
        at = AppTest.from_file(APP, default_timeout=30)
        at.session_state["job"] = job
        at.run()
        assert not at.exception
        _assert_inert([m.value for m in at.markdown])


def test_markup_in_a_transcript_file_never_becomes_a_label_or_markup():
    raw = ("WEBVTT\n\n00:00:01.000 --> 00:00:20.000\n<v <script>alert(1)</script>>Hello <img src=x onerror=alert(2)> all\n\n"
           "00:00:21.000 --> 00:00:23.000\n<b onmouseover='x'>Kid</b>: yes <script>alert(3)</script>\n")
    segs = anonymise(parse_text(raw))
    assert segs
    for s in segs:
        assert re.fullmatch(r"Tutor|Child \d+", s["speaker"])
        assert "<" not in s["text"]           # no tag survives; what is left is escaped again on the page


def test_control_characters_are_kept_out_of_the_pdf():
    assert report._latin("a\x00b\x1bc\x7fd") == "a b c d"


# ---------------------------------------------------------------- keys

def test_keys_are_masked_in_any_message(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "server-secret-value-123")
    text = mask_secrets(f"401 for {KEY}; server-secret-value-123; Authorization: Bearer abcdefgh12345678; mine=userkey99", "userkey99")
    for secret in (KEY, "server-secret-value-123", "abcdefgh12345678", "userkey99"):
        assert secret not in text
    assert text.count(MASK) == 4
    assert mask_secrets("Children spoke for 7 min; risk-free ask-me") == "Children spoke for 7 min; risk-free ask-me"


def test_a_key_in_an_ai_error_never_reaches_the_result(monkeypatch):
    def review(result, segs, key):
        raise LLMUnavailable(f"The provider refused the key {key}")
    monkeypatch.setattr(pipeline, "review", review)
    seen = []
    out = pipeline._ai_layer(sample_result(), [], KEY, lambda step, state, detail="": seen.append(detail))
    assert out["meta"]["ai_status"] == "failed"
    assert KEY not in json.dumps(out) and KEY not in " ".join(seen) and MASK in out["meta"]["ai_note"]


@pytest.mark.parametrize("mode", ["in_result", "in_error", "raised"])
def test_a_key_never_reaches_the_page_the_reports_or_the_log(mode, tmp_path, monkeypatch, capsys):
    server_key = "server-secret-value-123"
    monkeypatch.setenv("LLM_API_KEY", server_key)
    monkeypatch.setattr(ingest, "INCOMING", tmp_path)
    leak = f"provider said: invalid x-api-key {KEY} (server {server_key})"

    def from_link(url, progress=None):
        folder = tmp_path / "job"
        folder.mkdir()
        (folder / "recording.mp4").write_bytes(b"x")
        return ingest.Ingested(path=folder / "recording.mp4", folder=folder)

    def assess(ing, *, use_llm=False, api_key="", progress=None):
        assert api_key == KEY
        progress("ai", "failed", leak)
        if mode == "raised":
            raise RuntimeError(leak)
        if mode == "in_error":
            return {"error": leak}
        result = sample_result()
        result["summary"] = leak
        result["meta"].update({"ai_status": "failed", "ai_note": leak})
        return result

    monkeypatch.setattr(ingest, "from_link", from_link)
    monkeypatch.setattr(ingest, "probe_duration", lambda path: 60.0)
    monkeypatch.setattr(pipeline, "assess", assess)
    job = jobs.start(link="https://example.com/a.mp4", use_llm=True, api_key=KEY, source="Recording from your link")
    _wait(job)
    outputs = [json.dumps(job.snapshot()), repr(job), capsys.readouterr().out, capsys.readouterr().err]
    if job.result is not None:
        outputs += [report.to_json(job.result), report.to_pdf(job.result).decode("latin-1")]
        assert MASK in job.result["summary"]
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["job"] = job
    at.run()
    assert not at.exception
    outputs += [m.value for m in at.markdown] + [json.dumps(dict(at.query_params))]
    for text in outputs:
        assert KEY not in text and server_key not in text


def test_the_pdf_text_is_searchable_for_the_key_check():
    """The check above reads the PDF's bytes, so make sure a leaked word would be visible in them."""
    result = sample_result()
    result["summary"] = "UNMISTAKABLEWORD"
    pdf = report.to_pdf(result)
    import zlib
    streams = [zlib.decompress(m) for m in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.S) if m[:1] == b"x"]
    assert b"UNMISTAKABLEWORD" in pdf or any(b"UNMISTAKABLEWORD" in s for s in streams)


def test_the_page_address_carries_only_the_run_id_and_the_key_field_is_masked():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert re.findall(r"st\.query_params\[[\"'](\w+)[\"']\]\s*=", app) == ["run"]
    assert re.search(r"st\.text_input\([^)]*type=\"password\"[^)]*key=\"user_key\"", app, re.S)
    for name in ("api_key", "user_key", "LLM_API_KEY"):
        assert not re.search(rf"print\([^)]*{name}", app)
    for path in (ROOT / "src").glob("*.py"):
        assert not re.search(r"print\([^)]*(api_key|user_key|LLM_API_KEY\"\])", path.read_text(encoding="utf-8")), path.name


def test_the_failure_log_leaves_out_the_message(capsys):
    from src.log import log_failure
    message = "the provider refused " + KEY
    try:
        raise ValueError(message)
    except ValueError as e:
        log_failure("test", e)
    out = capsys.readouterr().out
    assert "ValueError" in out and KEY not in out and "provider refused" not in out


# ---------------------------------------------------------------- container, dependencies, Streamlit

def test_streamlit_protections_stay_on_and_nothing_for_developers_is_exposed():
    conf = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert conf["server"]["enableXsrfProtection"] is True and conf["server"]["enableCORS"] is True
    assert conf["global"]["developmentMode"] is False
    assert conf["client"]["showErrorDetails"] is False and conf["client"]["toolbarMode"] == "minimal"
    assert conf["server"]["fileWatcherType"] == "none" and conf["server"]["runOnSave"] is False
    assert conf["browser"]["gatherUsageStats"] is False
    launch = "\n".join(l for l in ((ROOT / "Dockerfile").read_text(encoding="utf-8")
                                   + (ROOT / "scripts" / "deploy_vps.sh").read_text(encoding="utf-8")).splitlines()
                       if not l.lstrip().startswith("#"))
    for off in ("enableXsrfProtection=false", "enableCORS=false", "developmentMode=true", "--global.", "--logger.level=debug",
                "showErrorDetails=true"):
        assert off.lower() not in launch.lower()


def test_the_container_is_started_locked_down():
    script = (ROOT / "scripts" / "deploy_vps.sh").read_text(encoding="utf-8")
    for flag in ("--read-only", "--cap-drop ALL", "--security-opt no-new-privileges", "--pids-limit 256", "--memory 3g",
                 "--memory-swap 3g", "--cpus 3", '--tmpfs "/home/user/app/work:', '--tmpfs "/tmp:', 'PORT="127.0.0.1:3025"'):
        assert flag in script, flag
    assert "--privileged" not in script and "docker.sock" not in script and "prune" not in script.replace("Never a prune", "")
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "USER user" in docker and "useradd -m -u 1000 user" in docker


def test_every_dependency_is_pinned_to_one_version():
    lines = [l.strip() for l in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()]
    lines = [l for l in lines if l and not l.startswith("#")]
    assert len(lines) > 20 and all(re.fullmatch(r"[A-Za-z0-9_.\-]+==[0-9][A-Za-z0-9.]*", l) for l in lines)
    names = {l.split("==")[0].lower() for l in lines}
    assert {"streamlit", "requests", "urllib3", "altair", "faster-whisper", "anthropic", "fpdf2"} <= names
