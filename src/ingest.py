"""Get one recording onto local disk: an upload or a link, then delete it afterwards.

Links: Google Drive share links (including Drive's large-file confirmation page)
and direct video URLs. Every failure is an IngestError with a plain sentence for
the page, never a stack trace.

Cleanup removes only what this module created: the run's own folder under
work/incoming, which also holds everything derived from the recording. Sample
recordings in data/ and their caches are never touched.
"""
from __future__ import annotations

import ipaddress
import re
import shutil
import socket
import time
import uuid
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path
from typing import BinaryIO, Callable
from urllib.parse import urlparse

import requests

from src.common import VIDEO_EXTS, WORK_DIR, file_key

MAX_UPLOAD_MB = 400  # keep in step with server.maxUploadSize in .streamlit/config.toml
MAX_LINK_MB = 2000  # links stream straight to disk, so they can be larger than uploads
MAX_BYTES = MAX_UPLOAD_MB * 1024 * 1024
MAX_LINK_BYTES = MAX_LINK_MB * 1024 * 1024
INCOMING = WORK_DIR / "incoming"
CHUNK = 1 << 20
DRIVE_URL = "https://drive.google.com/uc"

DownloadProgress = Callable[[int, int], None]  # (bytes so far, total or 0)

MSG_UNSHARED = ("This Google Drive file is not shared publicly. In Drive, open Share, set General access to "
                "\"Anyone with the link\", then paste the link again.")
MSG_BAD_LINK = "That link did not give us a video file. Paste a Google Drive share link or a direct link to a video."
MSG_TOO_BIG = f"That file is larger than the {MAX_UPLOAD_MB} MB upload limit. Put it on Google Drive and paste the link instead."
MSG_LINK_TOO_BIG = f"That file is larger than the {MAX_LINK_MB} MB limit."
MSG_NOT_VTT = ("That transcript file does not look like a .vtt transcript. Remove it, or add the .vtt file "
               "that came with the recording.")
MAX_VTT_MB = 5
MAX_VTT_BYTES = MAX_VTT_MB * 1024 * 1024
MSG_VTT_TOO_BIG = f"That transcript file is larger than {MAX_VTT_MB} MB. Remove it, or add a smaller .vtt file."
SWEEP_AFTER_SECONDS = 2 * 3600
MSG_NOT_VIDEO = "That file does not look like a video. Supported formats: " + ", ".join(sorted(e.lstrip(".") for e in VIDEO_EXTS)) + "."


class IngestError(Exception):
    """Message is safe to show to the user as is."""


@dataclass
class Ingested:
    path: Path
    folder: Path
    cache_key: str = field(default="")
    transcript: Path | None = None  # optional platform transcript, deleted with the recording

    @property
    def work_dir(self) -> Path:
        """Where this run keeps its derived files: private to the run, deleted by cleanup()."""
        return self.folder

    def cleanup(self) -> None:
        """Delete the recording and everything derived from it.

        Derived files live inside this run's own folder (see work_dir), never in a folder shared
        with another run: two runs of the same recording must not delete each other's files.
        """
        if INCOMING in self.folder.parents:
            shutil.rmtree(self.folder, ignore_errors=True)


# ---------------------------------------------------------------- validation

def _looks_like_video(head: bytes) -> bool:
    if head[:1] == b"<" or head.lstrip()[:1] == b"<":
        return False  # an HTML page, not a recording
    return (head[4:8] == b"ftyp"                       # mp4, mov, m4v
            or head[:4] == b"\x1a\x45\xdf\xa3"         # mkv, webm
            or (head[:4] == b"RIFF" and head[8:12] == b"AVI ")
            or head[4:8] in (b"moov", b"mdat", b"free", b"wide"))


def _new_folder() -> Path:
    folder = INCOMING / uuid.uuid4().hex
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _finish(folder: Path, dest: Path) -> Ingested:
    with dest.open("rb") as f:
        head = f.read(64)
    if not _looks_like_video(head):
        shutil.rmtree(folder, ignore_errors=True)
        raise IngestError(MSG_NOT_VIDEO)
    return Ingested(path=dest, folder=folder, cache_key=file_key(dest))


# ---------------------------------------------------------------- leftovers

def sweep(max_age_s: float = SWEEP_AFTER_SECONDS, keep: tuple[Path, ...] = ()) -> int:
    """Delete run folders that a crash or restart left behind. A folder goes when nothing in it
    has been written for max_age_s; folders of runs still in flight (keep) are never touched.
    Returns how many were removed."""
    if not INCOMING.is_dir():
        return 0
    cutoff, removed = time.time() - max_age_s, 0
    for folder in INCOMING.iterdir():
        if folder in keep:
            continue
        try:
            newest = max([folder.stat().st_mtime, *(p.stat().st_mtime for p in folder.rglob("*"))])
        except OSError:
            continue
        if newest < cutoff:
            if folder.is_dir():
                shutil.rmtree(folder, ignore_errors=True)
            else:
                folder.unlink(missing_ok=True)
            removed += 1
    return removed


# ---------------------------------------------------------------- upload

def from_upload(name: str, data: BinaryIO, progress: DownloadProgress | None = None) -> Ingested:
    ext = Path(name).suffix.lower()
    if ext not in VIDEO_EXTS:
        raise IngestError(MSG_NOT_VIDEO)
    folder = _new_folder()
    dest = folder / f"recording{ext}"
    total = 0
    try:
        with dest.open("wb") as out:
            while chunk := data.read(CHUNK):
                total += len(chunk)
                if total > MAX_BYTES:
                    raise IngestError(MSG_TOO_BIG)
                out.write(chunk)
                if progress:
                    progress(total, 0)
    except IngestError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return _finish(folder, dest)


def attach_transcript(ing: Ingested, data: BinaryIO) -> Ingested:
    """Save an optional platform transcript next to the recording, so cleanup deletes both."""
    from src.vtt import looks_like_vtt
    raw = data.read(MAX_VTT_BYTES + 1)
    if len(raw) > MAX_VTT_BYTES:
        ing.cleanup()
        raise IngestError(MSG_VTT_TOO_BIG)
    if not looks_like_vtt(raw.decode("utf-8", errors="replace")):
        ing.cleanup()
        raise IngestError(MSG_NOT_VTT)
    ing.transcript = ing.folder / "transcript.vtt"
    ing.transcript.write_bytes(raw)
    return ing


# ---------------------------------------------------------------- links

def _check_public_host(url: str) -> None:
    """Refuse non-http(s) schemes and addresses on our own network."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise IngestError(MSG_BAD_LINK)
    try:
        infos = socket.getaddrinfo(p.hostname, None)
    except OSError:
        raise IngestError("We could not reach that link. Check it and try again.") from None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise IngestError(MSG_BAD_LINK)


def drive_file_id(url: str) -> str | None:
    if "drive.google.com" not in url and "docs.google.com" not in url:
        return None
    m = re.search(r"/d/([\w-]{10,})", url) or re.search(r"[?&]id=([\w-]{10,})", url)
    return m.group(1) if m else ""


def _drive_form(html: str) -> tuple[str, dict[str, str]] | None:
    """Drive's large-file page is a form; read its action and hidden inputs instead of hard-coding a URL."""
    m = re.search(r'<form[^>]+id="download-form"[^>]*>', html) or re.search(r'<form[^>]+action="[^"]*download[^"]*"[^>]*>', html)
    if not m:
        return None
    action = re.search(r'action="([^"]+)"', m.group(0))
    if not action:
        return None
    start = html.find(m.group(0))
    body = html[start:html.find("</form>", start)]
    fields = {unescape(n): unescape(v) for n, v in re.findall(r'<input[^>]+name="([^"]+)"[^>]+value="([^"]*)"', body)}
    return unescape(action.group(1)), fields


def _is_html(resp: requests.Response) -> bool:
    return "text/html" in resp.headers.get("content-type", "").lower()


def _save(resp: requests.Response, dest: Path, progress: DownloadProgress | None) -> None:
    total = int(resp.headers.get("content-length") or 0)
    if total > MAX_LINK_BYTES:
        raise IngestError(MSG_LINK_TOO_BIG)
    done = 0
    with dest.open("wb") as out:
        for chunk in resp.iter_content(CHUNK):
            done += len(chunk)
            if done > MAX_LINK_BYTES:
                raise IngestError(MSG_LINK_TOO_BIG)
            out.write(chunk)
            if progress:
                progress(done, total)


def _fetch(url: str, session: requests.Session, params: dict | None = None) -> requests.Response:
    try:
        return session.get(url, params=params, stream=True, timeout=(10, 60), allow_redirects=True)
    except requests.RequestException:
        raise IngestError("We could not download from that link. Check it and try again.") from None


def from_link(url: str, progress: DownloadProgress | None = None) -> Ingested:
    url = url.strip()
    if not url:
        raise IngestError("Paste a link first.")
    _check_public_host(url)
    file_id = drive_file_id(url)
    if file_id == "":
        raise IngestError(MSG_BAD_LINK)
    folder = _new_folder()
    dest = folder / "recording.bin"
    try:
        with requests.Session() as session:
            session.headers["User-Agent"] = "Mozilla/5.0 (class-quality-assessor)"
            if file_id:
                resp = _fetch(DRIVE_URL, session, {"export": "download", "id": file_id})
                if resp.status_code in (401, 403, 404):
                    raise IngestError(MSG_UNSHARED)
                if _is_html(resp):
                    html = resp.text[:500_000]
                    form = _drive_form(html)
                    if not form:  # sign-in or "request access" page
                        raise IngestError(MSG_UNSHARED)
                    resp.close()
                    action, fields = form
                    resp = _fetch(action, session, fields)
                    if _is_html(resp):
                        raise IngestError(MSG_UNSHARED)
            else:
                resp = _fetch(url, session)
                if resp.status_code >= 400:
                    raise IngestError(MSG_BAD_LINK)
                if _is_html(resp):
                    raise IngestError(MSG_BAD_LINK)
            _save(resp, dest, progress)
            resp.close()
        # Name by content: a recognised video gets a sensible extension from the link, else .mp4.
        ext = Path(urlparse(url).path).suffix.lower()
        final = folder / f"recording{ext if ext in VIDEO_EXTS else '.mp4'}"
        dest.rename(final)
        return _finish(folder, final)
    except IngestError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise IngestError(MSG_BAD_LINK) from None


# ---------------------------------------------------------------- length and time estimate

# Measured on a laptop CPU: a 5-minute clip took about 77 s end to end (about 1 minute per 4 of video).
PROCESSING_SECONDS_PER_VIDEO_SECOND = 0.27
PROCESSING_FIXED_SECONDS = 10


def probe_duration(path: Path) -> float | None:
    """Length of the video in seconds, read from the file header; None if it cannot be read."""
    import subprocess

    import imageio_ffmpeg
    try:
        out = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(path)],
                             capture_output=True, text=True, timeout=30).stderr
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", out)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else None


def estimate_message(duration_s: float | None) -> str:
    if not duration_s:
        return "Processing takes roughly 1 minute for every 4 minutes of video."
    minutes = duration_s / 60
    wait = (PROCESSING_FIXED_SECONDS + PROCESSING_SECONDS_PER_VIDEO_SECOND * duration_s) / 60
    return (f"This recording is about {minutes:.0f} min long. Expect roughly {max(1, round(wait))} min to assess it "
            "(about 1 minute per 4 minutes of video; slower on a busy server).")
