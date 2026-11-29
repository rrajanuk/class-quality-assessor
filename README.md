---
title: Class Quality Assessor
emoji: 🎓
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 8501
pinned: false
---

# Class Quality Assessor

Upload an online class recording (or paste a link) and get a grade of **Poor / Average / Good / Excellent**, explained with timestamped, measured observations and two or three coaching points. Built for the Humaniti AI 24-Hour Build Challenge.

> Draft. Accuracy table, rubric details and final limitations are filled in once the rubric is tuned.

## How to run

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt                       # ffmpeg is bundled (imageio-ffmpeg)
cp .env.example .env                                  # optional: only needed for the AI review
streamlit run app.py
python -m src.pipeline path/to/class.mp4              # command line, prints the JSON result
python -m pytest tests -q
```

**Hosting (Docker on a VPS):** `scripts/deploy_vps.sh` pulls the repo, builds the image and replaces only the `class-assessor` container, published on `127.0.0.1:3025` for a reverse proxy (Caddy) to serve over HTTPS. The container has a 3 GB memory and 3 CPU limit, and reads `LLM_API_KEY`, `LLM_MODEL` and `DEMO_AI_LIMIT` from a `.env` file kept on the server (never in the repo). ffmpeg comes from the `imageio-ffmpeg` pip package and the face-detection model is in `src/assets/`, so there is nothing else to install. The container's disk is ephemeral, which suits the delete-after-processing rule. The same `Dockerfile` also works as a Hugging Face Docker Space (front matter above); there, add `--server.enableCORS=false --server.enableXsrfProtection=false` to the start command.

Environment variables (never commit real values): `LLM_API_KEY` (the demo's shared key), `LLM_MODEL` (default `claude-haiku-5-5`), `DEMO_AI_LIMIT` (default 5).

## Approach

1. **Measure locally, always.** Audio and sampled frames are extracted on the server; speech is transcribed with `faster-whisper`; face presence, lighting, background, camera-off stretches, talk time and tone are measured. Everything is cached by file hash.
2. **Deterministic rubric.** Four compliance gates cap the grade; tutor delivery (/30) and children's experience (/20) are scored separately and combined. Every observation carries a timestamp and a measurement. This layer needs no API key.
3. **Optional AI layer.** `claude-haiku-5-5` reads only short, name-redacted transcript excerpts (opening, closing and question stretches, capped at about 7,000 characters) plus the rubric's numbers. It scores four soft criteria 0-5 (introduction and rapport, welcome for new joiners, energy and warmth, conclusion), each backed by timestamps that must appear in the excerpts (any criterion without valid evidence is dropped), and writes the coaching points and reviewer note. `rubric.apply_judgements` swaps those scores in and regrades; the gates still cap the grade. Without a key, once the quota is used up, or if the call fails, the result says `grade_basis: "rules only"`.
4. **Coaching, not a verdict.** Output is two or three timestamped changes that would raise the grade, plus a one-line reviewer note.

The result has the same JSON shape with or without the AI layer; `meta.layers_used` and `meta.grade_basis` record what ran.

## Data-handling assumption

The organisers have not yet confirmed which external services are permitted (we asked). Until they do:

- No video, audio or images ever leave the machine or server.
- The LLM receives only short transcript excerpts with names replaced by placeholders. A final check refuses to send if a detected name survives redaction.
- The provider is swappable in one function, `_call_provider` in `src/explain.py`.
- Uploaded or downloaded recordings and all derived files are deleted after processing.
- Nothing is stored between sessions and there is no history page.

## Demo quota and keys

The hosted demo uses a shared key for a fixed number of AI-assisted assessments in total, then asks for the user's own key. A user's key is held in the browser session only and never stored or logged. Without a key or once the quota is used up, the rules-based grade and evidence still appear. The counter lives in `work/usage.json`, so it resets whenever the host redeploys or restarts (accepted for the demo; the real cap is the spend limit set in the provider's console). **Set a hard spend limit on the provider dashboard before deploying.**

## Accuracy on the ten labelled samples

**The grade comes from the rules and gates only.** The AI's four soft scores are shown as a second opinion from the transcript, with a note when they would have given a different grade; they do not change the grade. That was decided from the comparison below (output of `python -m scripts.evaluate --llm --fresh`). The "Rules + AI" column is the experiment in which the AI's scores were counted; it can be rerun with `AI_AFFECTS_GRADE=true`. The AI review saw only name-redacted excerpts and measurements, never the grade. No threshold was changed after seeing the AI results. Details are in `docs/findings.md`.

| Sample | Label | Rules only | Rules + AI | AI scores (intro, new joiners, tone, conclusion) |
|---|---|---|---|---|
| B472_2026-08-24 | Excellent | Excellent | Average (-2) | 3, 1, 2, 2 |
| B491_2026-06-29 | Excellent | Excellent | Good (-1) | 3, 3, 2, 3 |
| B435_2026-07-25 | Good | Good | Poor (-2) | 3, 1, 2, 1 |
| B552_2026-09-02 | Good | Excellent (+1) | Average (-1) | 1, 1, 2, 3 |
| B435_2026-08-28 | Average | Average | Average | 3, 1, 2, 3 |
| B516_2026-09-03 | Average | Average | Average | 2, 1, 2, 3 |
| B482_2026-09-02 | Poor | Poor | Poor | 1, 1, 2, 3 |
| B558_2026-09-05 | Poor | Good (+2) | Average (+1) | 4, not scored, 3, 1 |
| B392_2026-09-02 | Poor | Poor | Poor | 2, 1, 3, 3 |
| B441_2026-08-26 | Poor | Poor | Poor | 1, 1, 2, 1 |
| **Exact / within one grade** | | **8 of 10 / 9 of 10** | **5 of 10 / 8 of 10** | |

Rules only misses two classes whose faults are soft qualities the wording does not show: B558 (weak introduction and conclusion, low energy) and B552 (wanted a more pleasant interaction, and exactly on a band edge).
With the AI's scores counted, B558 improves by one grade, but four good or excellent classes are pulled down.

Why the AI does not set the grade: 8 of 10 exact with rules only against 5 of 10 with the AI's scores; the AI's scores are low and nearly flat (tone 2 of 5 for ten of the twelve recordings, new joiners 1 of 5 for ten of twelve); and tone is judged from a rough transcript without hearing a voice.

Caveat: the comparison favours the rules. They were designed while looking at these ten samples and their labels, while the AI scored blind. The rules' 8 of 10 is therefore optimistic, and an unseen recording will likely do worse.

## Limitations

- Transcription is imperfect (about 62-64% agreement with platform transcripts), so the rubric relies on robust signals such as counts, talk time and the presence of homework and wrap-up, not exact wording.
- Separating tutor from children by voice is approximate; the children's panel is labelled an estimate.
- Name redaction is heuristic and over-redacts on purpose.
- Large recordings take minutes on CPU; uploads are limited to 400 MB (Streamlit also holds an upload in server memory before it is written to disk, so larger files should use a link; links may be up to 2000 MB).
- Drive downloads need a file shared as "Anyone with the link".

## Future direction (not built)

Tutor tracking over weeks, academy dashboards, early warnings for struggling classes, logins and a history of assessments.
