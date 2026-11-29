"""One assessment running in the background, with progress the page can read at any time.

The run lives in its own thread, not in the page's script. A page redraw, a reconnect, a
reload or a second click therefore cannot cancel it or start another: the page looks the run
up (by the session, or by the id in the address after a reload) and shows its progress.

The recording, the transcript file and everything derived from them are deleted when the run
ends, whether it succeeded, failed or nobody is watching any more. Only the report stays, in
memory, for a short while.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, MutableMapping

from src import ingest, pipeline
from src.common import RunStopped
from src.log import log_failure, mask_secrets

# The page's steps: getting the recording, then the pipeline's five.
STEPS = [("get", "Recording received"), *pipeline.STEPS]
DOING = {"get": "Getting the recording", "audio": "Extracting the sound", "transcript": "Transcribing speech",
         "video": "Checking camera, lighting and background", "score": "Scoring against the rubric",
         "ai": "AI review of short, name-redacted excerpts"}
# Rough share of the total time each step takes, for the overall bar.
WEIGHTS = {"get": 0.04, "audio": 0.04, "transcript": 0.62, "video": 0.22, "score": 0.02, "ai": 0.06}
MSG_UNEXPECTED = "Something went wrong while reading that recording. Please try again, or try another file."
KEEP_REPORT_SECONDS = 30 * 60

# One assessment at a time on the whole server, and a short queue behind it.
MAX_WAITING = 1
RUN_LIMIT_SECONDS = 60 * 60           # from the moment a run gets its turn
HARD_STOP_GRACE_SECONDS = 5 * 60
MSG_BUSY = "The server is busy with other assessments. Please try again in a few minutes."
MSG_TOO_LONG = ("This assessment took longer than the time limit and was stopped. "
                "Try a shorter recording, or try again later.")
MSG_WAITING = "waiting for the assessment ahead of yours to finish"

_JOBS: dict[str, "Job"] = {}
_LOCK = threading.Lock()
_SLOT = threading.Lock()              # held by the one run that is working
_active = 0                           # runs working or waiting


class Busy(Exception):
    """The server already has a run working and a full queue."""


@dataclass
class Step:
    state: str = "pending"  # pending | running | done | skipped | failed
    detail: str = ""
    fraction: float = 0.0   # share of this step done, when the step can tell
    started: float | None = None
    ended: float | None = None


@dataclass
class Job:
    source: str = ""                     # what the page shows as the input, e.g. "Uploaded: name, 160 MB"
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started: float = field(default_factory=time.time)
    ended: float | None = None
    steps: dict[str, Step] = field(default_factory=lambda: {k: Step() for k, _ in STEPS})
    duration_s: float | None = None      # length of the recording, once known
    folder: Path | None = None
    result: dict | None = None
    error: str = ""
    deadline: float | None = None        # time.monotonic() after which the run is stopped
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def finished(self) -> bool:
        return self.ended is not None

    def update(self, step: str, state: str, detail: str = "") -> None:
        """The pipeline's progress callback. Safe to call from the worker thread.
        It is also where a run past its time limit is stopped: every stage reports here."""
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise RunStopped()
        now = time.time()
        with self._lock:
            s = self.steps.get(step)
            if s is None:
                return
            if state == "running":
                s.started = s.started or now
                m = re.fullmatch(r"(\d+)%", detail)
                if m:
                    s.fraction = max(s.fraction, int(m.group(1)) / 100)
                else:
                    s.detail = detail or s.detail
                s.state = state
                return
            s.state, s.detail = state, detail
            s.started = s.started or now
            s.ended = now
            keys = list(self.steps)
            nxt = keys.index(step) + 1
            if state == "done" and nxt < len(keys) and self.steps[keys[nxt]].state == "pending":
                self.steps[keys[nxt]].state = "running"   # the next step starts where this one ends
                self.steps[keys[nxt]].started = now

    def fail(self, message: str) -> None:
        now = time.time()
        with self._lock:
            self.error = message
            current = next((s for s in self.steps.values() if s.state == "running"), None) \
                or next((s for s in self.steps.values() if s.state == "pending"), None)
            if current:
                current.state, current.ended = "failed", now
                current.started = current.started or now

    def _expected(self, step: str) -> float | None:
        if not self.duration_s:
            return None
        total = ingest.PROCESSING_FIXED_SECONDS + ingest.PROCESSING_SECONDS_PER_VIDEO_SECOND * self.duration_s
        return total * WEIGHTS[step]

    def snapshot(self) -> dict:
        """Everything the progress card needs, as plain values."""
        now = self.ended or time.time()
        with self._lock:
            rows, overall = [], 0.0
            for key, label in STEPS:
                s = self.steps[key]
                took = (s.ended or now) - s.started if s.started else 0.0
                left = None
                if s.state in ("done", "skipped"):
                    share = 1.0
                elif s.state == "pending":
                    share = 0.0
                else:
                    expected = self._expected(key)
                    if s.fraction >= 0.03:
                        share = s.fraction
                        left = took * (1 - s.fraction) / s.fraction
                    elif expected:
                        share = min(0.9, took / expected)
                        left = max(0.0, expected - took)
                    else:
                        share = 0.0
                overall += WEIGHTS[key] * share
                rows.append({"key": key, "label": label, "doing": DOING[key], "state": s.state,
                             "detail": s.detail, "seconds": took, "left": left if s.state == "running" else None})
            return {"id": self.id, "source": self.source, "rows": rows, "overall": min(1.0, overall),
                    "elapsed": now - self.started, "finished": self.finished, "error": self.error,
                    "duration_s": self.duration_s}


def _hard_stop(job: Job) -> None:
    """Last resort, only where RUN_HARD_STOP=1 (the server): a run that ignored its time limit
    ends the process, and the container's restart policy brings the app back clean."""
    if not job.finished:
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] run {job.id[:8]} ignored its time limit; restarting", flush=True)
        os._exit(1)


def _work(job: Job, src: dict, use_llm: bool, api_key: str) -> None:
    global _active
    ing, held = None, False

    def safe(text: str) -> str:
        return mask_secrets(text, api_key)

    def progress(step: str, state: str, detail: str = "") -> None:
        job.update(step, state, safe(detail))

    try:
        job.update("get", "running", MSG_WAITING if _SLOT.locked() else "")
        _SLOT.acquire()
        held = True
        job.deadline = time.monotonic() + RUN_LIMIT_SECONDS
        if os.environ.get("RUN_HARD_STOP") == "1":
            watchdog = threading.Timer(RUN_LIMIT_SECONDS + HARD_STOP_GRACE_SECONDS, _hard_stop, args=(job,))
            watchdog.daemon = True
            watchdog.start()
        job.update("get", "running", "starting")
        ingest.check_space(work=True)
        if src.get("upload") is not None:
            ing = ingest.from_upload(src["upload_name"], src["upload"],
                                     progress=lambda done, _t: job.update("get", "running", f"{done / 1e6:.0f} MB copied"))
        else:
            ing = ingest.from_link(src["link"], progress=lambda done, total: job.update(
                "get", "running", f"{done / 1e6:.0f} of {total / 1e6:.0f} MB downloaded" if total
                else f"{done / 1e6:.0f} MB downloaded"))
        job.folder = ing.folder
        if src.get("vtt") is not None:
            ingest.attach_transcript(ing, src["vtt"])
        release = src.get("release")
        src.clear()                      # drop our references to the page's copy of the upload
        if release:
            release()
        job.duration_s = ingest.probe_duration(ing.path)
        job.update("get", "done", "")
        result = pipeline.assess(ing, use_llm=use_llm, api_key=api_key, progress=progress)
        if "error" in result:
            job.fail(safe(result["error"]))
        else:
            job.result = json.loads(safe(json.dumps(result)))   # no key in the report, whatever a library said
    except ingest.IngestError as e:
        job.fail(safe(str(e)))
    except RunStopped:
        job.fail(MSG_TOO_LONG)
    except Exception as e:               # never a traceback on the page; the server log gets it
        log_failure("run", e)
        job.fail(MSG_UNEXPECTED)
    finally:
        src.clear()
        if ing is not None:
            ing.cleanup()                # also when the run failed or nobody is watching
        job.ended = time.time()
        if held:
            _SLOT.release()
        with _LOCK:
            _active -= 1


def _tidy() -> None:
    """Forget old reports, and delete run folders a crash or restart left behind."""
    cutoff = time.time() - KEEP_REPORT_SECONDS
    with _LOCK:
        for jid in [j.id for j in _JOBS.values() if j.ended and j.ended < cutoff]:
            del _JOBS[jid]
        keep = tuple(j.folder for j in _JOBS.values() if j.folder and not j.finished)
    ingest.sweep(keep=keep)


def start(*, upload=None, upload_name: str = "", link: str = "", vtt=None, use_llm: bool = False,
          api_key: str = "", source: str = "", release: Callable[[], None] | None = None) -> Job:
    """Start one run in the background and return at once. Raises Busy when a run is working and
    the queue is full, and ingest.IngestError when the server is short of disk space."""
    global _active
    _tidy()
    ingest.check_space()
    job = Job(source=source)
    with _LOCK:
        if _active >= 1 + MAX_WAITING:
            raise Busy(MSG_BUSY)
        _active += 1
        _JOBS[job.id] = job
    src = {"upload": upload, "upload_name": upload_name, "link": link, "vtt": vtt, "release": release}
    threading.Thread(target=_work, args=(job, src, use_llm, api_key), daemon=True,
                     name=f"assess-{job.id[:8]}").start()
    return job


def start_once(holder: MutableMapping, **kwargs) -> Job:
    """The run guard: while this session has a run in flight, return it instead of starting another."""
    job = holder.get("job")
    if isinstance(job, Job) and not job.finished:
        return job
    holder["job"] = start(**kwargs)
    return holder["job"]


def get(job_id: str | None) -> Job | None:
    """Find a run by the id in the page address, for a page that was reloaded or reconnected."""
    with _LOCK:
        return _JOBS.get(job_id or "")
