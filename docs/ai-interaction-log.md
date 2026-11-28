# AI interaction log

Append only. Each entry: timestamp, session (A or B), the prompt lightly cleaned, a short summary, anything that failed.

## 2026-11-28 [B] Session B kickoff
**Prompt:** Read CLAUDE.md. You are Session B: own ingest, redact, explain, usage, report, pipeline, app.py and the README draft. Write pipeline with a stub until A lands; ingest for upload and Drive/direct links; redact + explain with a provider in one place (suggest provider and model, ask before any paid call); usage quota of 5; Streamlit app per the agreed design; README draft.
**Did:** Extended `redact.py` (kept A's `KEEP`/`name_tokens`/`Redactor` untouched) with whole-transcript name finding that ignores case and position, plus a leftover check. Wrote `usage.py` (locked global counter, reserve/release so only successful runs count), `explain.py` (excerpt selection, JSON-validated reply, timestamps not sent are dropped, grade never changed), `ingest.py` (Drive form parsing, HTML detection, size cap, public-host check, cleanup limited to files it created), `report.py`, `pipeline.py` with a visibly-labelled stub (`meta.stub`), `app.py`, README draft, tests.
**Decisions:** Python SDK `anthropic` for the provider call; suggested model `claude-haiku-5-5`. No paid call made.
**Failed / fixed:** vocative names failed the first redaction test (a mixed-case name was dropped); relaxed the rule. FPDF's own `h` attribute clashed with a helper method; renamed. A's `compute_features` currently takes a `Recording` and reads platform transcripts, so the pipeline stays on the stub until it takes `(video_path, work_dir, progress)`.
