"""Read a platform transcript (.vtt with "Speaker: text" cues) into plain segments."""
from __future__ import annotations

import re
from pathlib import Path

_TIME = re.compile(r"(\d+):(\d+):([\d.]+)\s*-->\s*(\d+):(\d+):([\d.]+)")


def _secs(h: str, m: str, s: str) -> float:
    return int(h) * 3600 + int(m) * 60 + float(s)


def parse_vtt(path: Path) -> list[dict]:
    """Return [{start, end, text, speaker}] in time order. Speaker may be ''."""
    segs: list[dict] = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8")):
        lines = [ln for ln in block.strip().splitlines() if ln.strip()]
        for i, ln in enumerate(lines):
            m = _TIME.search(ln)
            if not m:
                continue
            body = " ".join(lines[i + 1:]).strip()
            speaker, text = "", body
            # Speaker labels are free-form display names; split on the first ": ".
            if ": " in body and len(body.split(": ", 1)[0]) <= 60:
                speaker, text = body.split(": ", 1)
            segs.append({"start": _secs(*m.groups()[:3]), "end": _secs(*m.groups()[3:]),
                         "text": text.strip(), "speaker": speaker.strip()})
            break
    return segs
