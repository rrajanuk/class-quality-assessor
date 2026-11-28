"""Map each reviewer note in feedbacks.pdf to its recording.

Run from the repo root:  python -m scripts.map_feedback
Writes work/feedback.csv. Tutor names in the PDF are dropped, never written out.
"""
from __future__ import annotations

import csv
import re

from pypdf import PdfReader

from src.common import DATA_DIR, WORK_DIR, find_recordings

HEADINGS = {"excellent": "excellent", "good": "good", "average": "average", "weak": "weak",
            "known quality issues": "quality issue"}


def parse_notes() -> list[dict]:
    pdf = next(DATA_DIR.rglob("feedbacks.pdf"))
    text = " ".join(p.extract_text() for p in PdfReader(str(pdf)).pages)
    text = re.sub(r"\s+", " ", text)
    notes: list[dict] = []
    # Split into sections on "*Heading -*", then into numbered entries.
    parts = re.split(r"\*([A-Za-z ]+?)\s*-\s*\*", text)
    for heading, body in zip(parts[1::2], parts[2::2]):
        folder = HEADINGS.get(heading.strip().lower(), heading.strip().lower())
        for m in re.finditer(r"(B\d+)\s*\(([^)]*)\)[^-]*-{3,}\s*(.*?)(?=\s\d\.\s+B\d+|$)", body):
            d = re.match(r"(\d{1,2})/(\d{1,2})/(\d+)", m.group(2))
            day, month = (int(d.group(1)), int(d.group(2))) if d else (0, 0)
            notes.append({"folder": folder, "batch": m.group(1), "raw_date": m.group(2),
                          "day": day, "month": month, "note": m.group(3).strip()})
    return notes


def main() -> None:
    notes = parse_notes()
    recs = [r for r in find_recordings() if r.folder != "demo"]
    rows, used = [], set()
    for r in recs:
        y, mo, d = (int(x) for x in r.date.split("-"))
        cands = [n for n in notes if n["batch"] == r.batch and n["folder"] == r.folder]
        row = {"id": r.rid, "folder": r.folder, "label": r.label, "note": "", "match": "NO NOTE"}
        if cands:
            n = cands[0]
            used.add(id(n))
            exact = (n["day"], n["month"]) == (d, mo) and re.fullmatch(rf"\d+/\d+/({y}|{y % 100})", n["raw_date"])
            row["note"] = n["note"]
            row["match"] = "ok" if exact else f"batch+folder match, date in note is '{n['raw_date']}'"
        rows.append(row)
    for n in notes:
        if id(n) not in used:
            rows.append({"id": f"{n['batch']} ({n['raw_date']})", "folder": n["folder"], "label": "",
                         "note": n["note"], "match": "NOTE WITHOUT FILE"})
    WORK_DIR.mkdir(exist_ok=True)
    with (WORK_DIR / "feedback.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["id", "folder", "label", "match", "note"])
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(f"{r['id']:<17} {r['folder']:<14} [{r['match']}]\n    {r['note']}")
    print(f"\n{len(notes)} notes, {len(recs)} graded recordings")


if __name__ == "__main__":
    main()
