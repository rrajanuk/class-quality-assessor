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
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path
from typing import BinaryIO, Callable
from urllib.parse import urljoin, urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

from src.common import ROOT, VIDEO_EXTS, WORK_DIR, RunStopped, file_key

MAX_UPLOAD_MB = 400  # keep in step with server.maxUploadSize in .streamlit/config.toml
MAX_LINK_MB = 600  # links stream straight to disk, so they can be larger than uploads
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
MSG_UNREACHABLE = "We could not reach that link. Check it and try again."
MSG_SLOW = "The download took too long and was stopped. Try again, or upload the file instead."
MSG_NO_SPACE = "The server is short of space at the moment, so no new assessment can start. Please try again later."
ALLOWED_PORTS = (80, 443)
MAX_REDIRECTS = 3
CONNECT_TIMEOUT_S = 10
READ_TIMEOUT_S = 30           # the longest wait for the next piece of the file
DOWNLOAD_LIMIT_S = 20 * 60    # the whole download
MIN_FREE_DISK_BYTES = 3 * 1024 ** 3   # on the server's own disk
MIN_FREE_WORK_BYTES = 1024 ** 3       # where recordings are kept: room for one recording and what is derived from it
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

def _container(head: bytes) -> str:
    """The video container the first bytes belong to, as a file extension; '' if none we accept.
    The file's own name plays no part: a file is what its content says it is."""
    if head[4:8] in (b"ftyp", b"moov", b"mdat", b"free", b"wide"):
        return ".mp4"                                  # mp4, mov, m4v
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return ".mkv"                                  # mkv, webm
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return ".avi"
    return ""


def _has_video_stream(path: Path) -> bool:
    """True when the decoder finds a real video stream in the file. It may open that one local file only."""
    import imageio_ffmpeg
    try:
        out = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-nostdin", "-protocol_whitelist", "file",
                              "-i", str(path)], capture_output=True, text=True, errors="replace", timeout=30,
                             stdin=subprocess.DEVNULL).stderr
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(re.search(r"Stream #\d+:\d+.*: Video:", out))


def check_space(work: bool = False) -> None:
    """Refuse a new run when the server's disk is nearly full. With work=True, asked when a run gets
    its turn, also when the place recordings are kept has no room for one more."""
    INCOMING.mkdir(parents=True, exist_ok=True)
    try:
        low = shutil.disk_usage(ROOT).free < MIN_FREE_DISK_BYTES
        if work and not low:
            low = shutil.disk_usage(INCOMING).free < MIN_FREE_WORK_BYTES
    except OSError:
        low = True
    if low:
        raise IngestError(MSG_NO_SPACE)


def _new_folder() -> Path:
    folder = INCOMING / uuid.uuid4().hex
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _finish(folder: Path, dest: Path) -> Ingested:
    """Accept the saved file only if its content is a video, and name it by that content."""
    with dest.open("rb") as f:
        ext = _container(f.read(64))
    if ext:
        final = folder / f"recording{ext}"
        if final != dest:
            dest.rename(final)
        if _has_video_stream(final):
            return Ingested(path=final, folder=folder, cache_key=file_key(final))
    shutil.rmtree(folder, ignore_errors=True)
    raise IngestError(MSG_NOT_VIDEO)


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
    """Save an upload. `name` is never used for a path or trusted for the type; the content decides."""
    folder = _new_folder()
    dest = folder / "recording.bin"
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
    except BaseException:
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

# Addresses a link may never reach: this machine, the server's own networks (Docker's bridges
# included), link-local and cloud metadata addresses, and ranges that are not on the public internet.
_BLOCKED = [ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
    "192.0.0.0/24", "192.0.2.0/24", "192.168.0.0/16", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24",
    "224.0.0.0/4", "240.0.0.0/4",
    "::/96", "64:ff9b::/96", "64:ff9b:1::/48", "100::/64", "2001::/32", "2001:db8::/32", "2002::/16",
    "fc00::/7", "fe80::/10", "fec0::/10", "ff00::/8")]


def _is_public(address: str) -> bool:
    """True only for an address on the public internet. An IPv4 address written inside an IPv6 one
    is judged as the IPv4 address it is; the other ways of wrapping one are refused outright."""
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not any(ip in net for net in _BLOCKED if net.version == ip.version)


def _resolve(host: str, port: int) -> list[str]:
    """Every address the name resolves to, IPv4 first."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    found = list(dict.fromkeys(info[4][0] for info in infos))
    return sorted(found, key=lambda a: ":" in a)


def _checked(url: str) -> tuple[str, str]:
    """(host, the address to connect to) for a URL we are willing to fetch; IngestError otherwise.
    http or https only, ports 80 and 443 only, and every address the host resolves to must be public."""
    try:
        p = urlparse(url)
        port = p.port or {"http": 80, "https": 443}.get(p.scheme, 0)
    except ValueError:
        raise IngestError(MSG_BAD_LINK) from None
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password or port not in ALLOWED_PORTS:
        raise IngestError(MSG_BAD_LINK)
    try:
        addresses = _resolve(p.hostname, port)
    except (OSError, UnicodeError):
        raise IngestError(MSG_UNREACHABLE) from None
    if not addresses or not all(_is_public(a) for a in addresses):
        raise IngestError(MSG_BAD_LINK)
    return p.hostname.lower(), addresses[0]


def _pinned_adapter(pins: dict[str, str]) -> HTTPAdapter:
    """An adapter that connects only to the address _checked approved for each host. The name is not
    looked up a second time, so it cannot point somewhere else between the check and the connection.
    The host name is still what TLS verifies and what the server is asked for."""

    class Pinned:
        def _new_conn(self):
            name = self._dns_host
            address = pins.get(name.strip("[]").rstrip(".").lower())
            if address is None:
                raise OSError("this host was not checked")
            self._dns_host = address
            try:
                return super()._new_conn()
            finally:
                self._dns_host = name

    class Http(Pinned, HTTPConnection):
        pass

    class Https(Pinned, HTTPSConnection):
        pass

    class HttpPool(HTTPConnectionPool):
        ConnectionCls = Http

    class HttpsPool(HTTPSConnectionPool):
        ConnectionCls = Https

    class Adapter(HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            super().init_poolmanager(*args, **kwargs)
            self.poolmanager.pool_classes_by_scheme = {"http": HttpPool, "https": HttpsPool}

    return Adapter(max_retries=0)


def _session() -> requests.Session:
    session = requests.Session()
    session.trust_env = False            # no proxy or credentials taken from the environment
    session.pins = {}
    adapter = _pinned_adapter(session.pins)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.headers["User-Agent"] = "Mozilla/5.0 (class-quality-assessor)"
    return session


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


def _save(resp: requests.Response, dest: Path, progress: DownloadProgress | None, deadline: float) -> None:
    """Stream to disk. Stops at once when the size cap or the time limit is passed."""
    try:
        total = int(resp.headers.get("content-length") or 0)
    except ValueError:
        total = 0
    if total > MAX_LINK_BYTES:
        raise IngestError(MSG_LINK_TOO_BIG)
    done = 0
    with dest.open("wb") as out:
        for chunk in resp.iter_content(CHUNK):
            done += len(chunk)
            if done > MAX_LINK_BYTES:
                raise IngestError(MSG_LINK_TOO_BIG)
            if time.monotonic() > deadline:
                raise IngestError(MSG_SLOW)
            out.write(chunk)
            if progress:
                progress(done, total)


def _page_text(resp: requests.Response, limit: int = 500_000) -> str:
    """The start of an HTML page, never more than `limit` bytes of it."""
    return resp.raw.read(limit, decode_content=True).decode("utf-8", errors="replace")


def _get(session: requests.Session, url: str, params: dict | None = None) -> requests.Response:
    """One request, no redirects followed, to the address that was checked for this URL."""
    host, address = _checked(url)
    session.pins[host] = address
    try:
        return session.get(url, params=params, stream=True, timeout=(CONNECT_TIMEOUT_S, READ_TIMEOUT_S),
                           allow_redirects=False)
    except requests.RequestException:
        raise IngestError("We could not download from that link. Check it and try again.") from None


def _fetch(url: str, session: requests.Session, params: dict | None = None) -> requests.Response:
    """Follow at most MAX_REDIRECTS redirects by hand, checking each new address like the first."""
    for _ in range(MAX_REDIRECTS + 1):
        resp = _get(session, url, params)
        if resp.status_code not in (301, 302, 303, 307, 308):
            return resp
        target = resp.headers.get("location")
        here = resp.url
        resp.close()
        if not target:
            raise IngestError(MSG_BAD_LINK)
        url, params = urljoin(here, target), None
    raise IngestError(MSG_BAD_LINK)


def from_link(url: str, progress: DownloadProgress | None = None) -> Ingested:
    url = url.strip()
    if not url:
        raise IngestError("Paste a link first.")
    _checked(url)
    file_id = drive_file_id(url)
    if file_id == "":
        raise IngestError(MSG_BAD_LINK)
    deadline = time.monotonic() + DOWNLOAD_LIMIT_S
    folder = _new_folder()
    dest = folder / "recording.bin"
    try:
        with _session() as session:
            if file_id:
                resp = _fetch(DRIVE_URL, session, {"export": "download", "id": file_id})
                if resp.status_code in (401, 403, 404):
                    raise IngestError(MSG_UNSHARED)
                if _is_html(resp):
                    form = _drive_form(_page_text(resp))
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
            try:
                _save(resp, dest, progress, deadline)
            finally:
                resp.close()
        return _finish(folder, dest)
    except (IngestError, RunStopped):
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
    import imageio_ffmpeg
    try:
        out = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-nostdin", "-protocol_whitelist", "file",
                              "-i", str(path)], capture_output=True, text=True, errors="replace", timeout=30,
                             stdin=subprocess.DEVNULL).stderr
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
