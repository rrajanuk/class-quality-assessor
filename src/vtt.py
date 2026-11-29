"""Read a platform transcript (.vtt with speaker labels) into plain segments.

`parse_vtt` keeps the labels as written, for local measurement only. `anonymise`
swaps every label for Tutor / Child 1, 2... and must be applied before any of the
text is shown, stored or sent anywhere.
"""
from __future__ import annotations

import re
from pathlib import Path

from src.redact import name_tokens, redact_with

_TIME = re.compile(r"(?:(\d+):)?(\d+):([\d.]+)\s*-->\s*(?:(\d+):)?(\d+):([\d.]+)")
_VOICE = re.compile(r"<v(?:\.[^ >]*)?\s+([^>]+)>")  # <v Speaker Name>text</v>
_TAG = re.compile(r"<[^>]+>")
TUTOR = "Tutor"
TURN_GAP_S = 2.0  # cues by the same speaker closer than this are one turn


def _secs(h: str | None, m: str, s: str) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + float(s)


def parse_text(raw: str) -> list[dict]:
    """Return [{start, end, text, speaker}] in time order. Speaker may be ''."""
    segs: list[dict] = []
    for block in re.split(r"\n\s*\n", raw.replace("\r\n", "\n").lstrip("﻿")):
        lines = [ln for ln in block.strip().splitlines() if ln.strip()]
        for i, ln in enumerate(lines):
            m = _TIME.search(ln)
            if not m:
                continue
            body = " ".join(lines[i + 1:]).strip()
            speaker, text = "", body
            voice = _VOICE.search(body)
            if voice:
                speaker, text = voice.group(1), _TAG.sub("", body)
            # Speaker labels are free-form display names; split on the first ": ".
            elif ": " in body and len(body.split(": ", 1)[0]) <= 60:
                speaker, text = body.split(": ", 1)
            g = m.groups()
            segs.append({"start": _secs(*g[:3]), "end": _secs(*g[3:]),
                         "text": _TAG.sub("", text).strip(), "speaker": speaker.strip()})
            break
    return sorted(segs, key=lambda s: s["start"])


def parse_vtt(path: Path) -> list[dict]:
    return parse_text(Path(path).read_text(encoding="utf-8", errors="replace"))


def looks_like_vtt(raw: str) -> bool:
    """Judged by content, not by the file's name: text, the WEBVTT header, and at least one cue timing."""
    head = raw[:20000]
    return "\x00" not in head and head.lstrip("\ufeff").startswith("WEBVTT") and bool(_TIME.search(head))


def roles(segs: list[dict]) -> dict[str, str]:
    """Label -> "Tutor" or "Child n". The tutor is the label with the most talk time;
    every other label is a child, numbered from the one who spoke most."""
    total: dict[str, float] = {}
    for s in segs:
        if s.get("speaker"):
            total[s["speaker"]] = total.get(s["speaker"], 0.0) + max(0.0, s["end"] - s["start"])
    order = sorted(total, key=lambda k: -total[k])
    return {label: TUTOR if i == 0 else f"Child {i}" for i, label in enumerate(order)}


def relabel(segs: list[dict]) -> list[dict]:
    """Copies of the segments with the speaker field replaced by its role. The text is left
    alone, so use this only for local counting, never for anything shown, stored or sent."""
    role = roles(segs)
    return [{**s, "speaker": role.get(s.get("speaker", ""), "")} for s in segs]


def anonymise(segs: list[dict]) -> list[dict]:
    """Copies of the segments with labels replaced by roles, in the speaker field and in the text."""
    role = roles(segs)
    tokens: dict[str, str] = {}
    for label, r in role.items():
        for tok in name_tokens(label):
            tokens.setdefault(tok, r)
    out = []
    for s in segs:
        text = s["text"]
        for label, r in sorted(role.items(), key=lambda kv: -len(kv[0])):
            text = re.sub(re.escape(label), r, text, flags=re.I)
        for r in set(tokens.values()):
            text = redact_with(text, {t for t, v in tokens.items() if v == r}, r)
        out.append({**s, "text": text, "speaker": role.get(s.get("speaker", ""), "")})
    return out


def speaker_summary(segs: list[dict]) -> dict:
    """The children's-panel numbers from anonymised segments, in the shape speakers.separate returns."""
    spoken = [s for s in segs if s.get("speaker")]
    turns: list[list] = []  # [start, end, role]
    for s in spoken:
        if turns and turns[-1][2] == s["speaker"] and s["start"] - turns[-1][1] < TURN_GAP_S:
            turns[-1][1] = max(turns[-1][1], s["end"])
        else:
            turns.append([s["start"], s["end"], s["speaker"]])
    child = [t for t in turns if t[2] != TUTOR]
    total = sum(t[1] - t[0] for t in turns)
    dist: dict[str, dict] = {}
    for a, b, r in child:
        d = dist.setdefault(r, {"speaker": r, "turns": 0, "seconds": 0.0})
        d["turns"] += 1
        d["seconds"] += b - a
    rows = sorted(dist.values(), key=lambda d: -d["turns"])
    return {
        "windows": [(s["start"], s["end"], s["speaker"] != TUTOR) for s in spoken],
        "tutor_spans": [(a, b) for a, b, r in turns if r == TUTOR],
        "child_spans": [(a, b, r) for a, b, r in child],
        "talk_share": round(sum(b - a for a, b, _ in child) / total, 3) if total else 0.0,
        "distinct_speakers": len(rows),
        "turn_distribution": [{**d, "seconds": round(d["seconds"])} for d in rows],
        "child_turns": len(child),
        "reliability": "from platform transcript", "separation": None, "pitch_gap_semitones": None,
    }
