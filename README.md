# Class Quality Assessor

Upload an online class recording (or paste a link) and get a grade of **Poor / Average / Good / Excellent**, explained with timestamped, measured observations and two or three coaching points. Built for the Humaniti AI 24-Hour Build Challenge.

> Draft. Accuracy table, rubric details and final limitations are filled in once the rubric is tuned.

## How to run

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
# ffmpeg must be on PATH (on a host: packages.txt lists it)
cp .env.example .env                                  # optional: only needed for the AI review
streamlit run app.py
python -m src.pipeline path/to/class.mp4              # command line, prints the JSON result
python -m pytest tests -q
```

Environment variables (never commit real values): `LLM_API_KEY` (the demo's shared key), `LLM_MODEL` (default `claude-haiku-5-5`), `DEMO_AI_LIMIT` (default 5).

## Approach

1. **Measure locally, always.** Audio and sampled frames are extracted on the server; speech is transcribed with `faster-whisper`; face presence, lighting, background, camera-off stretches, talk time and tone are measured. Everything is cached by file hash.
2. **Deterministic rubric.** Four compliance gates cap the grade; tutor delivery (/30) and children's experience (/20) are scored separately and combined. Every observation carries a timestamp and a measurement. This layer needs no API key.
3. **Optional AI layer.** A small, low-cost model reads only short, name-redacted transcript excerpts (opening, closing and question stretches, capped at about 7,000 characters) plus the rubric's numbers. It writes the summary, coaching points and reviewer note and judges rapport, warmth, introduction and conclusion. It may cite only timestamps it was given (anything else is dropped) and it never changes the grade.
4. **Coaching, not a verdict.** Output is two or three timestamped changes that would raise the grade, plus a one-line reviewer note.

The result has the same JSON shape with or without the AI layer; `meta.layers_used` records what ran.

## Data-handling assumption

The organisers have not yet confirmed which external services are permitted (we asked). Until they do:

- No video, audio or images ever leave the machine or server.
- The LLM receives only short transcript excerpts with names replaced by placeholders. A final check refuses to send if a detected name survives redaction.
- The provider is swappable in one function, `_call_provider` in `src/explain.py`.
- Uploaded or downloaded recordings and all derived files are deleted after processing.
- Nothing is stored between sessions and there is no history page.

## Demo quota and keys

The hosted demo uses a shared key for a fixed number of AI-assisted assessments in total, then asks for the user's own key. A user's key is held in the browser session only and never stored or logged. Without a key or once the quota is used up, the rules-based grade and evidence still appear. The counter lives in `work/usage.json`, so it resets if the host redeploys. **Set a hard spend limit on the provider dashboard before deploying.**

## Accuracy on the ten labelled samples

_Placeholder: Session A pastes the output of `scripts/evaluate.py` here, misses included._

## Limitations

- Transcription is imperfect (about 62-64% agreement with platform transcripts), so the rubric relies on robust signals such as counts, talk time and the presence of homework and wrap-up, not exact wording.
- Separating tutor from children by voice is approximate; the children's panel is labelled an estimate.
- Name redaction is heuristic and over-redacts on purpose.
- Large recordings take minutes on CPU; uploads are limited to 1000 MB.
- Drive downloads need a file shared as "Anyone with the link".

## Future direction (not built)

Tutor tracking over weeks, academy dashboards, early warnings for struggling classes, logins and a history of assessments.
