"""PDF and JSON export of one assessment. Contains no recording, audio or frames."""
from __future__ import annotations

import json
import re
import time

from fpdf import FPDF

FOOTER = "Built for the Humaniti AI Build Challenge"
PRIVACY = "The recording and everything derived from it was deleted after processing."


def to_json(result: dict) -> str:
    return json.dumps(result, indent=2, ensure_ascii=False)


def _latin(text: object) -> str:
    """Built-in PDF fonts are latin-1 only; swap common punctuation, replace the rest."""
    s = str(text)
    for a, b in {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "..."}.items():
        s = s.replace(a, b)
    # Malayalam, Hindi or any other script the font cannot draw: say so in English, never "????".
    s = _OTHER_SCRIPT.sub("[wording in another script]", s)
    s = _CONTROL.sub(" ", s)
    return s.encode("latin-1", "replace").decode("latin-1")


_CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]")  # control characters have no place in a report
_OTHER_SCRIPT = re.compile(r"[^\x00-\xff]+(?:[\s,.;:!?-]+[^\x00-\xff]+)*")
PLATFORM = "from platform transcript"
DEVICE_NOTE = ("Speaker labels come from the platform transcript. A label is a device or account, "
               "so children sharing a device count as one.")


def counted(criterion: dict) -> bool:
    """False for a criterion that is shown but does not count towards the grade."""
    return criterion.get("counted", True)


def unique(evidence: list[dict]) -> list[dict]:
    """Evidence lines without repeats of the same timestamp and note."""
    seen, out = set(), []
    for e in evidence or []:
        key = (e.get("t"), e.get("note"))
        if key not in seen:
            seen.add(key)
            out.append(e)
    return out


def children_label(children: dict) -> str:
    """How sure the children's numbers are, for headings: "estimate" or "from platform transcript"."""
    return PLATFORM if children.get("reliability") == PLATFORM else "estimate"


def speaker_name(label: str) -> str:
    """CHILD_1 -> Child 1; platform-transcript roles are already written that way."""
    m = re.fullmatch(r"CHILD_(\w+)", label or "")
    return f"Child {m.group(1)}" if m else label


def duration_text(seconds: float) -> str:
    return f"{int(seconds) // 60} min"


def talk_text(seconds: float) -> str:
    """Talk time in minutes, for the list of who spoke."""
    return "under 1 min" if seconds < 45 else f"about {max(1, round(seconds / 60))} min"


def one_to_one(children: dict) -> bool:
    return children.get("class_type") == "one_to_one"


def sources_text(meta: dict) -> str:
    """Where the words and the speaker labels came from, for the line under the summary."""
    speakers = "the platform transcript" if meta.get("speaker_source") == "platform transcript" else "the sound (estimate)"
    return f"words from our {meta.get('transcript_source', 'speech-to-text')}, speakers from {speakers}"


# The page's colours, so the PDF reads as the same report.
INK, INK2, LINE, PAPER, WHITE = (22, 32, 46), (75, 88, 104), (221, 226, 234), (244, 246, 249), (255, 255, 255)
ACCENT = (47, 75, 216)
GRADE_RGB = {"Excellent": (11, 107, 94), "Good": (47, 111, 181), "Average": (183, 121, 31), "Poor": (179, 38, 30)}
STATUS_RGB = {"pass": (11, 107, 94), "warning": (183, 121, 31), "fail": (179, 38, 30), "not_judged": (138, 148, 163)}
APP_NAME = "Class Quality Assessor"
LOW_NOTE = "The voices could not be told apart well enough to show who talked most."
NO_NOTE = "A written reviewer note comes with the AI review, which did not run for this assessment."
PAD = 4.0


class _Pdf(FPDF):
    """Small layout helpers. Every string goes through _latin; every box is measured before it is drawn."""

    generated = ""

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(*INK2)
        w = self.epw / 3
        self.cell(w, 5, APP_NAME, align="L")
        self.cell(w, 5, f"Generated {self.generated}", align="C")
        self.cell(w, 5, f"Page {self.page_no()} of {{nb}}", align="R")

    def need(self, h: float) -> None:
        """Start a new page when a block of this height would not fit on this one."""
        if self.get_y() + h > self.h - self.b_margin:
            self.add_page()

    def height(self, w: float, text: object, size: float = 10, style: str = "", lh: float = 5) -> float:
        s = _latin(text)
        if not s.strip():
            return 0.0
        self.set_font("Helvetica", style, size)
        return lh * len(self.multi_cell(w, lh, s, dry_run=True, output="LINES"))

    def put(self, x: float, y: float, w: float, text: object, size: float = 10, style: str = "",
            lh: float = 5, colour: tuple = INK, align: str = "L") -> float:
        """Text in a column starting at (x, y); returns the y under it."""
        s = _latin(text)
        if not s.strip():
            return y
        self.set_font("Helvetica", style, size)
        self.set_text_color(*colour)
        self.set_xy(x, y)
        self.multi_cell(w, lh, s, align=align, new_x="LEFT", new_y="NEXT")
        return self.get_y()

    def box(self, x: float, y: float, w: float, h: float, fill: tuple = WHITE, border: tuple | None = LINE) -> None:
        self.set_fill_color(*fill)
        self.set_draw_color(*(border or fill))
        self.set_line_width(0.3)
        self.rect(x, y, w, h, style="DF", round_corners=True, corner_radius=2)

    def rule(self, y: float) -> None:
        self.set_draw_color(*LINE)
        self.set_line_width(0.2)
        self.line(self.l_margin, y, self.l_margin + self.epw, y)

    def section(self, title: str, right: str = "", keep: float = 24) -> None:
        """A section heading with an optional score on the right, kept with what follows it."""
        self.need(10 + keep)
        y = self.get_y() + 5
        self.put(self.l_margin, y, self.epw, title, 13, "B", 6)
        if right:
            self.put(self.l_margin, y, self.epw, right, 11, "B", 6, INK2, "R")
        self.rule(y + 7.5)
        self.set_y(y + 9.5)

    def mark(self, x: float, y: float, status: str) -> None:
        """The page's round status mark, drawn with lines so it needs no special font."""
        d = 7.0
        self.set_fill_color(*STATUS_RGB[status])
        self.ellipse(x, y, d, d, style="F")
        cx, cy = x + d / 2, y + d / 2
        self.set_draw_color(*WHITE)
        self.set_line_width(0.7)
        if status == "pass":
            self.line(cx - 1.7, cy + 0.1, cx - 0.5, cy + 1.4)
            self.line(cx - 0.5, cy + 1.4, cx + 1.8, cy - 1.4)
        elif status == "fail":
            self.line(cx - 1.4, cy - 1.4, cx + 1.4, cy + 1.4)
            self.line(cx - 1.4, cy + 1.4, cx + 1.4, cy - 1.4)
        elif status == "warning":
            self.line(cx, cy - 1.9, cx, cy + 0.5)
            self.line(cx, cy + 1.5, cx, cy + 1.7)
        else:
            self.line(cx - 1.5, cy, cx + 1.5, cy)


def ai_view_line(result: dict) -> str:
    """One line for under the grade when the AI's reading would have given a different grade."""
    view = result.get("meta", {}).get("ai_view") or {}
    if not view.get("grade") or view["grade"] == result.get("grade"):
        return ""
    return (f"The AI's reading of the transcript suggests {view['grade']}; "
            "the grade above is based on measured evidence.")


def ai_opinion(criterion: dict, meta: dict) -> tuple[str, list[dict]]:
    """("AI second opinion: x/5 (from transcript only)", evidence) for a soft criterion, or ("", [])."""
    if criterion.get("ai_score") is not None:
        return (f"AI second opinion: {criterion['ai_score']}/{criterion['max']} (from transcript only)",
                criterion.get("ai_evidence") or [])
    why = (meta.get("ai_not_applicable") or {}).get(criterion["name"])
    if why is not None:
        return "AI second opinion: not applicable (from transcript only)" + (f": {why}" if why else ""), []
    return "", []


STATUS_LABEL = {"pass": "PASS", "fail": "FAIL", "warning": "WARNING", "not_judged": "NOT JUDGED"}


def gate_status(g: dict) -> str:
    """Session A's gate status; older results only had the boolean."""
    return g.get("status") or ("pass" if g.get("passed") else "fail")


def gates_passed(gates: list[dict]) -> int:
    return sum(gate_status(g) == "pass" for g in gates)


TS_W = 17.0      # width of the timestamp column
SCORE_W = 14.0   # width of a criterion's score column


def _evidence(pdf: _Pdf, x: float, w: float, e: dict) -> None:
    """One timestamped line: the time in its own column, the note beside it."""
    h = max(4.5, pdf.height(w - TS_W, e.get("note", ""), 9, "", 4.5))
    pdf.need(h)
    y = pdf.get_y()
    pdf.put(x, y, TS_W, e.get("t", ""), 8.5, "B", 4.5, ACCENT)
    pdf.put(x + TS_W, y, w - TS_W, e.get("note", ""), 9, "", 4.5, INK2)
    pdf.set_y(y + h)


def _criterion(pdf: _Pdf, c: dict, meta: dict, first: bool) -> None:
    """Score on the left; name, timestamps and evidence on the right; then the AI's view if any."""
    x, w = pdf.l_margin + SCORE_W, pdf.epw - SCORE_W
    ev = unique(c["evidence"])
    pdf.need(8 + 5.5 + (pdf.height(w - TS_W, ev[0].get("note", ""), 9, "", 4.5) if ev else 0))
    if not first:
        pdf.rule(pdf.get_y() + 1.5)
        pdf.set_y(pdf.get_y() + 3)
    y = pdf.get_y()
    pdf.put(pdf.l_margin, y, SCORE_W, f"{c['score']}/{c['max']}", 11, "B", 5.5)
    pdf.put(x, y, w, c["name"], 10, "B", 5.5)
    pdf.set_y(max(pdf.get_y(), y + 5.5))
    for e in ev:
        _evidence(pdf, x, w, e)
    line, ai_ev = ai_opinion(c, meta)
    if line:
        pdf.need(pdf.height(w, line, 9, "B", 4.5) + 1)
        pdf.set_y(pdf.put(x, pdf.get_y() + 1, w, line, 9, "B", 4.5))
        for e in unique(ai_ev):
            _evidence(pdf, x, w, e)


def _criteria(pdf: _Pdf, criteria: list[dict], meta: dict) -> None:
    for i, c in enumerate(criteria):
        _criterion(pdf, c, meta, first=i == 0)


def _header(pdf: _Pdf, result: dict) -> None:
    meta, tu, ch = result["meta"], result["tutor"], result["children"]
    x0, w0 = pdf.l_margin, pdf.epw
    pdf.put(x0, pdf.get_y(), w0, "Class quality assessment", 18, "B", 9)
    pdf.set_y(pdf.get_y() + 2)

    badge_w, gap = 44.0, 6.0
    sum_w = w0 - 2 * PAD - badge_w - gap
    bits = [duration_text(meta["duration_s"])]
    if meta.get("language_name"):
        bits.append(f"Language: {meta['language_name']}")
    bits += [f"Confidence: {result.get('confidence', '')}", f"Grade basis: {meta.get('grade_basis', 'rules only')}",
             f"Sources: {sources_text(meta)}"]
    metaline = "  |  ".join(bits)
    warning = "Note: " + meta["language_warning"] if meta.get("language_warning") else ""
    view = ai_view_line(result)
    kids_label = "" if ch.get("reliability") == PLATFORM else " (estimate)"
    scores = [("Tutor delivery", f"{tu['score']}/{tu['max']}"),
              (f"Children's experience{kids_label}", f"{ch['score']}/{ch['max']}"),
              ("Compliance", f"{gates_passed(result['gates'])} of {len(result['gates'])}")]

    top_h = max(18.0, pdf.height(sum_w, result.get("summary", ""), 11, "", 5.5))
    score_h = 15.0
    inner = w0 - 2 * PAD
    below = [(metaline, 8.5, "", INK2), (warning, 9, "B", INK), (view, 9, "", INK2)]
    below_h = sum(pdf.height(inner, t, size, style, 4.5) + 1.5 for t, size, style, _ in below if t)
    total = PAD + top_h + 4 + score_h + 3 + below_h + PAD - 1.5
    pdf.need(total)
    y0 = pdf.get_y()
    pdf.box(x0, y0, w0, total)

    # Grade badge: the page's colour, with the word in white so it also reads in black and white.
    pdf.put(x0 + PAD, y0 + PAD, badge_w, "GRADE", 7.5, "B", 4, INK2)
    pdf.box(x0 + PAD, y0 + PAD + 5, badge_w, 12, GRADE_RGB.get(result["grade"], INK2), None)
    pdf.put(x0 + PAD, y0 + PAD + 7.5, badge_w, result["grade"], 15, "B", 7, WHITE, "C")
    pdf.put(x0 + PAD + badge_w + gap, y0 + PAD, sum_w, result.get("summary", ""), 11, "", 5.5)

    # Score box: three cells in one bordered row.
    ys = y0 + PAD + top_h + 4
    pdf.box(x0 + PAD, ys, inner, score_h, PAPER)
    cell = inner / len(scores)
    for i, (label, value) in enumerate(scores):
        cx = x0 + PAD + i * cell
        if i:
            pdf.set_draw_color(*LINE)
            pdf.line(cx, ys + 2, cx, ys + score_h - 2)
        pdf.put(cx + 3, ys + 2.5, cell - 6, label, 8, "", 4, INK2)
        pdf.put(cx + 3, ys + 7, cell - 6, value, 13, "B", 6)

    y = ys + score_h + 3
    for text, size, style, colour in below:
        if text:
            y = pdf.put(x0 + PAD, y, inner, text, size, style, 4.5, colour) + 1.5
    pdf.set_y(y0 + total)


def _gates(pdf: _Pdf, gates: list[dict]) -> None:
    """Boxed cards, two to a row: status mark and word, name, timestamp, evidence."""
    pdf.section("Compliance", f"{gates_passed(gates)} of {len(gates)} passed")
    gap = 4.0
    w = (pdf.epw - gap) / 2
    tw = w - 2 * PAD - 10

    def card_h(g: dict) -> float:
        return (PAD + pdf.height(tw, g["name"], 10, "B", 5) + 4.5
                + pdf.height(tw, g["evidence"], 9, "", 4.5) + PAD)

    for i in range(0, len(gates), 2):
        row = gates[i:i + 2]
        h = max(max(card_h(g) for g in row), 2 * PAD + 7)
        pdf.need(h + gap)
        y0 = pdf.get_y()
        for j, g in enumerate(row):
            x = pdf.l_margin + j * (w + gap)
            status = gate_status(g)
            pdf.box(x, y0, w, h)
            pdf.mark(x + PAD, y0 + PAD, status)
            tx = x + PAD + 10
            y = pdf.put(tx, y0 + PAD, tw, g["name"], 10, "B", 5)
            pdf.put(tx, y, tw, STATUS_LABEL[status] + (f"  |  {g['t']}" if g.get("t") else ""), 8, "B", 4.5)
            pdf.put(tx, y + 4.5, tw, g["evidence"], 9, "", 4.5, INK2)
        pdf.set_y(y0 + h + gap)


def _children(pdf: _Pdf, ch: dict, meta: dict) -> None:
    x0, w0 = pdf.l_margin, pdf.epw
    pdf.section(f"Children's experience ({children_label(ch)})", f"{ch['score']}/{ch['max']}", keep=40)
    if ch.get("reliability") == PLATFORM:
        pdf.set_y(pdf.put(x0, pdf.get_y(), w0, DEVICE_NOTE, 8.5, "", 4.5, INK2) + 1.5)

    n, top2 = ch["distinct_speakers"], ch.get("top_two_turn_share")
    stats = [(f"{ch['talk_share']:.0%}", "talk share")]
    if one_to_one(ch):
        stats.append(("1", "child who spoke"))
    else:
        stats += [(str(n), "child who spoke" if n == 1 else "children who spoke"),
                  (f"{top2:.0%}" if top2 is not None and n >= 2 else "-", "of turns to the top two")]
    gap, sh = 4.0, 15.0
    sw = (w0 - gap * 2) / 3
    y0 = pdf.get_y()
    for i, (value, label) in enumerate(stats):
        x = x0 + i * (sw + gap)
        pdf.box(x, y0, sw, sh, PAPER)
        pdf.put(x + 3, y0 + 2.5, sw - 6, value, 13, "B", 6)
        pdf.put(x + 3, y0 + 8.5, sw - 6, label, 8, "", 4, INK2)
    pdf.set_y(y0 + sh + 3)

    if one_to_one(ch):
        text = ("One-to-one class. Any other voice may be a parent, so it is listed as Other speaker.")
        pdf.set_y(pdf.put(x0, pdf.get_y(), w0, text, 9, "", 4.5, INK2) + 1)
    dist = ch.get("turn_distribution") or []
    low = ch.get("reliability") == "low"
    # The same choice the page makes: bars only where the page shows the breakdown.
    if not one_to_one(ch) and not (n >= 2 and not low and len(dist) >= 2):
        text = (LOW_NOTE if low else "One child's voice was picked out, so there is no comparison between children."
                if n == 1 else "No child's voice was picked out in this recording.")
        pdf.set_y(pdf.put(x0, pdf.get_y(), w0, text, 9, "", 4.5, INK2) + 1)
    elif dist:
        pdf.need(6 + 5.5 * min(len(dist), 4))
        pdf.set_y(pdf.put(x0, pdf.get_y(), w0, "Who got to talk", 10, "B", 5.5))
        most = max(d["turns"] for d in dist) or 1
        name_w, bar_w = 34.0, 70.0
        for d in dist:
            pdf.need(5.5)
            y = pdf.get_y()
            pdf.put(x0, y, name_w, speaker_name(d["speaker"]), 9, "", 4.5)
            pdf.set_fill_color(*ACCENT)
            pdf.rect(x0 + name_w, y + 0.8, max(0.6, bar_w * d["turns"] / most), 3, style="F")
            pdf.put(x0 + name_w + bar_w + 3, y, w0 - name_w - bar_w - 3,
                    f"{d['turns']} turns, {talk_text(d['seconds'])}", 9, "", 4.5, INK2)
            pdf.set_y(y + 5.5)
    if ch.get("trend"):
        pdf.need(pdf.height(w0, ch["trend"], 9, "", 4.5) + 2)
        pdf.set_y(pdf.put(x0, pdf.get_y() + 1, w0, ch["trend"], 9, "", 4.5, INK2))
    pdf.set_y(pdf.get_y() + 2)
    _criteria(pdf, [c for c in ch.get("criteria", []) if counted(c)], meta)


def _coaching(pdf: _Pdf, points: list[dict]) -> None:
    x0, w0 = pdf.l_margin, pdf.epw
    pdf.section("Three things to coach next", keep=30)
    if not points:
        pdf.set_y(pdf.put(x0, pdf.get_y(), w0, "No coaching points for this class: nothing scored low enough "
                          "to need one.", 9, "", 4.5, INK2))
        return
    tw = w0 - 2 * PAD
    for p in points:
        h = (PAD + 5.5 + 4 + pdf.height(tw, p["what_happened"], 10, "", 5) + 1.5 + 4
             + pdf.height(tw, p["try_instead"], 10, "", 5) + PAD)
        pdf.need(h + 3)
        y0 = pdf.get_y()
        pdf.box(x0, y0, w0, h)
        pdf.put(x0 + PAD, y0 + PAD, tw, p["t"], 9, "B", 4.5, ACCENT)
        y = pdf.put(x0 + PAD, y0 + PAD + 5.5, tw, "WHAT HAPPENED", 7.5, "B", 4, INK2)
        y = pdf.put(x0 + PAD, y, tw, p["what_happened"], 10, "", 5) + 1.5
        y = pdf.put(x0 + PAD, y, tw, "TRY INSTEAD", 7.5, "B", 4, INK2)
        pdf.put(x0 + PAD, y, tw, p["try_instead"], 10, "", 5)
        pdf.set_y(y0 + h + 3)


def _note(pdf: _Pdf, note: str) -> None:
    """The reviewer note in the page's dark band."""
    x0, w0 = pdf.l_margin, pdf.epw
    tw = w0 - 2 * (PAD + 1)
    h = PAD + 5 + pdf.height(tw, note, 11, "", 5.5) + PAD
    pdf.need(h + 6)
    y0 = pdf.get_y() + 4
    pdf.box(x0, y0, w0, h, INK, None)
    pdf.put(x0 + PAD + 1, y0 + PAD, tw, "REVIEWER NOTE", 7.5, "B", 4, (185, 194, 208))
    pdf.put(x0 + PAD + 1, y0 + PAD + 5, tw, note, 11, "", 5.5, WHITE)
    pdf.set_y(y0 + h + 2)


def to_pdf(result: dict) -> bytes:
    """The report as a PDF, laid out like the page: header card, compliance cards, the two panels,
    coaching cards and the reviewer note."""
    pdf = _Pdf()
    pdf.generated = time.strftime("%d %b %Y")
    pdf.set_margins(15, 14, 15)
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.set_title("Class quality assessment")
    pdf.add_page()
    meta, tu, ch = result["meta"], result["tutor"], result["children"]
    x0, w0 = pdf.l_margin, pdf.epw

    _header(pdf, result)
    _gates(pdf, result["gates"])

    pdf.section("Tutor delivery", f"{tu['score']}/{tu['max']}")
    _criteria(pdf, [c for c in tu["criteria"] if counted(c)], meta)

    _children(pdf, ch, meta)

    if result.get("strengths"):
        pdf.section("Strengths")
        for s in result["strengths"]:
            pdf.need(pdf.height(w0 - 5, s, 10, "", 5))
            y = pdf.get_y()
            pdf.put(x0, y, 5, "-", 10, "", 5)
            pdf.set_y(pdf.put(x0 + 5, y, w0 - 5, s, 10, "", 5))

    _coaching(pdf, result["coaching_points"])
    _note(pdf, result.get("reviewer_note") or NO_NOTE)

    other = [c for c in [*tu["criteria"], *ch.get("criteria", [])] if not counted(c)]
    if other:
        pdf.section("Other observations (not graded)")
        _criteria(pdf, other, meta)

    pdf.need(16)
    y = pdf.put(x0, pdf.get_y() + 4, w0, PRIVACY, 9, "", 4.5, INK2)
    pdf.put(x0, y + 1, w0, FOOTER, 9, "I", 4.5, INK2)  # last line of the report
    return bytes(pdf.output())
