"""Replace personal names with placeholders before text is shown or sent anywhere.

Names come from two places: speaker display names (when a platform transcript has
them) and capitalised words in running text that are not ordinary English. The
second rule over-redacts on purpose; losing a word is cheaper than leaking a name.
"""
from __future__ import annotations

import re

# Capitalised words that are safe to keep. Deliberately small: class vocabulary only.
KEEP = set("""
i i'm i'll i've i'd ok okay yes no yeah hello hi hey bye thank thanks please sorry good very nice great
excellent super superb correct right wrong well done now so and but then next today tomorrow yesterday
monday tuesday wednesday thursday friday saturday sunday english hindi malayalam tamil kannada telugu
chess king queen rook bishop knight pawn pawns check checkmate mate stalemate castle castling board
white black square squares file rank diagonal capture move moves piece pieces opening endgame puzzle
puzzles homework class teacher sir ma'am mam madam miss everyone all children kids guys dear
what where when why who which how can could do does did is are was were will would shall should
the a an this that these those it he she we you they my your our his her their me us him them
let let's see look tell say wait come go one two three four five six seven eight nine ten
if in on at to from for of with as by or not also here there up down out
google zoom whatsapp youtube
""".split())

_WORD = re.compile(r"[A-Za-z][A-Za-z']+")


def name_tokens(display_name: str) -> list[str]:
    """Alphabetic tokens of a display name that are long enough to be a name."""
    return [t.lower() for t in _WORD.findall(display_name) if len(t) >= 3 and t.lower() not in KEEP]


class Redactor:
    """Stable placeholders: the tutor is [TUTOR], children are [CHILD_n], others [NAME]."""

    def __init__(self, speakers: list[str] | None = None, tutor: str | None = None) -> None:
        self.token_map: dict[str, str] = {}
        self.speaker_map: dict[str, str] = {}
        n = 0
        for sp in speakers or []:
            if sp == tutor:
                tag = "[TUTOR]"
            else:
                n += 1
                tag = f"[CHILD_{n}]"
            self.speaker_map[sp] = tag
            for tok in name_tokens(sp):
                self.token_map.setdefault(tok, tag)

    def speaker(self, name: str) -> str:
        return self.speaker_map.get(name, "[SPEAKER]" if name else "")

    def text(self, text: str) -> str:
        def sub(m: re.Match) -> str:
            w = m.group(0)
            low = w.lower()
            if low in self.token_map:
                return self.token_map[low]
            if w[0].isupper() and low not in KEEP and m.start() > 0:
                # Capitalised, not class vocabulary, not the first word: treat as a name.
                prev = text[:m.start()].rstrip()
                if prev and prev[-1] not in ".?!…":
                    return "[NAME]"
            return w
        out = _WORD.sub(sub, text)
        return re.sub(r"[\w.+-]+@[\w.-]+|\b\d{6,}\b", "[REDACTED]", out)


# ---------------------------------------------------------------- whole-transcript redaction
# Used before any text leaves the machine. Works on Whisper text, which has no
# speaker display names and unreliable casing, so names are inferred from how a
# word is capitalised across the whole transcript, then removed everywhere,
# ignoring case and position. A separate keep-list: KEEP above is shared with
# features.py and must not change.

_SAFE_EXTRA = set("""
because remember really actually maybe just only first second third last again always never
january february march april may june july august september october november december
chessboard homework warm welcome today's lesson lesson's session group team
""".split())
_SAFE = KEEP | _SAFE_EXTRA
_SENT_END = ".?!…"


def find_names(texts: list[str], known: set[str] | None = None) -> set[str]:
    """Lower-cased tokens that look like personal names across all texts."""
    cap_mid: dict[str, int] = {}
    cap_start: dict[str, int] = {}
    vocative: dict[str, int] = {}
    lower: dict[str, int] = {}
    for text in texts:
        for m in _WORD.finditer(text):
            w, low = m.group(0), m.group(0).lower()
            if len(w) < 3 or low in _SAFE or w.isupper():
                continue
            if not w[0].isupper():
                lower[low] = lower.get(low, 0) + 1
                continue
            prev = text[:m.start()].rstrip()
            if not prev or prev[-1] in _SENT_END:
                cap_start[low] = cap_start.get(low, 0) + 1
                if text[m.end():m.end() + 1] == ",":
                    vocative[low] = vocative.get(low, 0) + 1
            else:
                cap_mid[low] = cap_mid.get(low, 0) + 1
    names = {t.lower() for t in (known or set())}
    for low in set(cap_mid) | set(cap_start):
        caps = cap_mid.get(low, 0) + cap_start.get(low, 0)
        if (cap_mid.get(low, 0) or vocative.get(low, 0)) and lower.get(low, 0) <= 3 * caps:
            names.add(low)
        elif cap_start.get(low, 0) >= 3 and not lower.get(low, 0):
            names.add(low)
    return names


def redact_with(text: str, names: set[str], tag: str = "[NAME]") -> str:
    if names:
        rx = re.compile(r"\b(" + "|".join(sorted(map(re.escape, names), key=len, reverse=True)) + r")\b", re.I)
        text = rx.sub(tag, text)
    return re.sub(r"[\w.+-]+@[\w.-]+|\b\d{6,}\b", "[REDACTED]", text)


def redact_segments(segs: list[dict], speakers: Redactor | None = None) -> tuple[list[dict], set[str]]:
    """Copies of segments with text redacted. Returns (segments, names found)."""
    known = set(speakers.token_map) if speakers else set()
    names = find_names([s["text"] for s in segs], known)
    out = []
    for s in segs:
        text = redact_with(s["text"], names)
        if speakers:
            text = speakers.text(text)
        out.append({**s, "text": text, **({"speaker": speakers.speaker(s["speaker"])} if speakers and s.get("speaker") else {})})
    return out, names


def leftovers(texts: list[str], names: set[str]) -> list[str]:
    """Names still present in texts; an empty list means safe to send."""
    blob = " ".join(texts).lower()
    return sorted(n for n in names if re.search(r"\b" + re.escape(n) + r"\b", blob))
