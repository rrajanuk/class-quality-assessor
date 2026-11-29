"""Shared helpers: locating recordings, stable cache keys, label mapping."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
WORK_DIR = ROOT / "work"

VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi"}


class RunStopped(BaseException):
    """A run went past its time limit. Raised from the progress callback, so the stage in hand stops.
    Not an Exception, so no `except Exception` on the way up can swallow it and let the run carry on."""

# Folder name -> grade the app must output.
LABELS = {
    "excellent": "Excellent",
    "good": "Good",
    "average": "Average",
    "weak": "Poor",
    "quality issue": "Poor",
    "demo": "",  # ungraded smoke test
}
FOLDER_ORDER = ["excellent", "good", "average", "weak", "quality issue", "demo"]


@dataclass(frozen=True)
class Recording:
    path: Path
    folder: str
    label: str
    batch: str  # e.g. "B435"; empty for demo
    date: str  # ISO date from the filename, empty if absent
    transcript: Path | None  # platform-provided .vtt, if one sits next to it

    @property
    def rid(self) -> str:
        """Short name-free identifier, unique across the sample set."""
        if self.batch:
            return f"{self.batch}_{self.date}" if self.date else self.batch
        return re.sub(r"[^a-z0-9]+", "_", self.path.stem.lower()).strip("_")


def file_key(path: Path) -> str:
    """Cheap content hash: size plus first and last MiB. Enough to key caches."""
    size = path.stat().st_size
    h = hashlib.sha1(str(size).encode())
    with path.open("rb") as f:
        h.update(f.read(1 << 20))
        if size > (1 << 21):
            f.seek(-(1 << 20), 2)
            h.update(f.read(1 << 20))
    return h.hexdigest()[:16]


def cache_dir(path: Path, work_dir: Path | str | None = None) -> Path:
    """Per-recording cache folder under the work directory, keyed by content hash."""
    d = Path(work_dir or WORK_DIR) / "cache" / file_key(path)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _match_transcript(video: Path) -> Path | None:
    vtts = list(video.parent.glob("*.vtt"))
    batch = re.search(r"B\d+", video.name)
    if batch:
        hits = [v for v in vtts if batch.group(0) in v.name]
        return hits[0] if len(hits) == 1 else None
    # No batch ID (demo): match on the distinguishing word in the name.
    words = set(re.findall(r"[a-z]+", video.stem.lower())) - {"demo", "transcript"}
    hits = [v for v in vtts if words & set(re.findall(r"[a-z]+", v.stem.lower()))]
    return hits[0] if len(hits) == 1 else None


def find_recordings(data_dir: Path = DATA_DIR) -> list[Recording]:
    out: list[Recording] = []
    for p in sorted(data_dir.rglob("*")):
        if p.suffix.lower() not in VIDEO_EXTS:
            continue
        folder = p.parent.name.lower()
        batch = re.search(r"B\d+", p.name)
        date = re.search(r"\d{4}-\d{2}-\d{2}", p.name)
        out.append(
            Recording(
                path=p,
                folder=folder,
                label=LABELS.get(folder, ""),
                batch=batch.group(0) if batch else "",
                date=date.group(0) if date else "",
                transcript=_match_transcript(p),
            )
        )
    out.sort(key=lambda r: (FOLDER_ORDER.index(r.folder) if r.folder in FOLDER_ORDER else 99, r.rid))
    return out


def hms(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"
