"""PDF and JSON export of one assessment. Contains no recording, audio or frames."""
from __future__ import annotations

import json
import re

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


class _Pdf(FPDF):
    def heading(self, text: str) -> None:
        self.ln(2)
        self.set_font("Helvetica", "B", 12)
        self.cell(0, 7, _latin(text), new_x="LMARGIN", new_y="NEXT")
        self.set_font("Helvetica", "", 10)

    def para(self, text: str, bold: bool = False) -> None:
        self.set_font("Helvetica", "B" if bold else "", 10)
        self.multi_cell(0, 5, _latin(text), new_x="LMARGIN", new_y="NEXT")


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


def to_pdf(result: dict) -> bytes:
    pdf = _Pdf()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 10, "Class quality assessment", new_x="LMARGIN", new_y="NEXT")
    meta = result["meta"]
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, _latin(f"Grade: {result['grade']}  (confidence: {result.get('confidence', '')})"), new_x="LMARGIN", new_y="NEXT")
    if meta.get("language_warning"):
        pdf.para("Note: " + meta["language_warning"], bold=True)
    if ai_view_line(result):
        pdf.para(ai_view_line(result))
    pdf.para(result.get("summary", ""))
    ch, tu = result["children"], result["tutor"]
    passed = gates_passed(result["gates"])
    pdf.para(f"Tutor delivery {tu['score']}/{tu['max']}   |   Children's experience {ch['score']}/{ch['max']} "
             f"({children_label(ch)})   |   "
             f"Compliance gates passed {passed}/{len(result['gates'])}   |   Duration {duration_text(meta['duration_s'])}   |   "
             + (f"Language: {meta['language_name']}   |   " if meta.get("language_name") else "")
             + f"Grade basis: {meta.get('grade_basis', 'rules only')}")
    pdf.para(f"Sources: {sources_text(meta)}.")

    pdf.heading("Compliance gates")
    for g in result["gates"]:
        pdf.para(f"{STATUS_LABEL[gate_status(g)]}  {g['name']} [{g.get('t', '')}]: {g['evidence']}")

    def criterion(c: dict) -> None:
        pdf.para(f"{c['name']}  {c['score']}/{c['max']}", bold=True)
        for e in unique(c["evidence"]):
            pdf.para(f"  [{e['t']}] {e['note']}")
        line, ai_ev = ai_opinion(c, meta)
        if line:
            pdf.para(f"  {line}")
            for e in unique(ai_ev):
                pdf.para(f"    [{e['t']}] {e['note']}")

    pdf.heading("Tutor delivery")
    for c in tu["criteria"]:
        if counted(c):
            criterion(c)

    pdf.heading(f"Children's experience ({children_label(ch)})")
    if ch.get("reliability") == PLATFORM:
        pdf.para(DEVICE_NOTE)
    if one_to_one(ch):
        pdf.para(f"One-to-one class. Talk share {ch['talk_share']:.0%}. Any other voice may be a parent, "
                 "so it is listed as Other speaker.")
    else:
        pdf.para(f"Talk share {ch['talk_share']:.0%}; children who spoke: {ch['distinct_speakers']}")
    for d in ch["turn_distribution"]:
        pdf.para(f"  {speaker_name(d['speaker'])}: {d['turns']} turns, {talk_text(d['seconds'])}")
    if ch.get("trend"):
        pdf.para(ch["trend"])
    for c in ch.get("criteria", []):
        if counted(c):
            criterion(c)

    if result.get("strengths"):
        pdf.heading("Strengths")
        for s in result["strengths"]:
            pdf.para(f"- {s}")

    pdf.heading("Three things to coach next")
    for c in result["coaching_points"]:
        pdf.para(f"[{c['t']}] {c['what_happened']}", bold=True)
        pdf.para(f"  Try instead: {c['try_instead']}")

    pdf.heading("Reviewer note")
    pdf.para(result.get("reviewer_note", ""))

    other = [c for c in [*tu["criteria"], *ch.get("criteria", [])] if not counted(c)]
    if other:
        pdf.heading("Other observations (not graded)")
        for c in other:
            criterion(c)
    pdf.ln(3)
    pdf.para(PRIVACY)
    pdf.ln(2)
    pdf.set_font("Helvetica", "I", 9)
    pdf.cell(0, 6, FOOTER, new_x="LMARGIN", new_y="NEXT")  # last line of the report
    return bytes(pdf.output())
