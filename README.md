# Class Quality Assessor

**Live app: https://assessor.robinrajan.me**

Upload an online class recording (or paste a link) and get a grade of **Poor / Average / Good / Excellent**, explained with timestamped, measured observations and two or three coaching points. Built for the Humaniti AI 24-Hour Build Challenge.

## How to run locally

Python 3.11 or newer. Nothing else to install: ffmpeg comes from the `imageio-ffmpeg` package and the face-detection model is in `src/assets/`.

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # optional: only needed for the AI review
streamlit run app.py                                  # the page, at http://localhost:8501
python -m src.pipeline path/to/class.mp4              # command line, prints the JSON result (add --llm for the AI review)
python -m pytest tests -q
```

Environment variables (never commit real values): `LLM_API_KEY` (the key for the AI review), `LLM_MODEL` (default `claude-haiku-5-5`), `DEMO_AI_LIMIT` (default 10), `AI_AFFECTS_GRADE` (default off; see Accuracy).

With no key the app still returns the grade and evidence from the rules. Only the written review is missing.

**Hosting (Docker on a VPS):** `scripts/deploy_vps.sh` pulls the repo, builds the image and replaces only the `class-assessor` container, published on `127.0.0.1:3025` for a reverse proxy (Caddy) to serve over HTTPS. The container has a 3 GB memory and 3 CPU limit, and reads its variables from a `.env` file kept on the server, never in the repo. The container's disk is ephemeral, which suits the delete-after-processing rule.

## Approach

Measure facts on the server, let simple rules decide the grade, and use the AI only where language helps: explaining and coaching.

1. **Local measurement (always runs).** Audio and one frame every 20 seconds are extracted on the server. Speech is transcribed with `faster-whisper` (`base`). The app measures the academy backdrop, face presence and brightness, stretches without the tutor on screen, speech level against background, talk time, questions, names used, greeting, closing and homework phrases, and a rough split of tutor and child voices.
2. **Compliance gates.** Four checks, each with its measurement and a timestamp. A failed gate caps the grade.

   | Gate | If it fails |
   |---|---|
   | Branded background present | Capped at Poor |
   | Face visible and well lit | Capped at Average; at Poor if the face is never visible |
   | Audio and video clear | Capped at Average |
   | Tutor camera on throughout | Warning only (see Limitations) |

3. **Rules decide the grade.** Tutor delivery (seven criteria, /35) and children's experience (/20, labelled an estimate) are scored 0-5 per criterion from the measurements. Criteria that did not move with the reviewers' grades are shown but not counted. The grade is the share of counted points (Excellent from 80%, Good from 60%, Average from 45%), then capped by the gates. This needs no API key and gives the same answer every time.
4. **AI explains and coaches.** `claude-haiku-5-5` reads short, name-redacted transcript excerpts (the opening, the closing and a few question stretches, at most about 7,000 characters) and a few measurements. It never sees the grade or the rules' scores. It writes the summary, two or three timestamped coaching points and a reviewer note. Any timestamp it cites must appear in the excerpts it was sent, or the point is dropped.
5. **AI second opinion on soft criteria.** The AI also scores introduction and rapport, welcome for new joiners, encouraging words, and the conclusion, 0-5 against written anchors, or marks one "not applicable" when the excerpts give nothing to judge. These appear beside the rules' scores as "AI second opinion (from transcript only)". If they would have given a different grade, the page says so in one line. They do not change the grade; the Accuracy section explains why.

The JSON result has the same shape with or without the AI. `meta.layers_used`, `meta.grade_basis` and `meta.ai_view` record what ran and what the AI thought. The page offers the result as a PDF and as JSON.

## Data-handling assumption

We asked the organisers which AI services were permitted and got no reply. So we assumed the strictest reading:

- No video, audio or images ever leave the server. Transcription and all video checks run locally.
- The AI receives only short transcript excerpts with names replaced by placeholders. A final check refuses to send anything if a detected name survives redaction.
- The provider is called from one function, `_call_provider` in `src/explain.py`, so it can be swapped if the organisers name one.
- The uploaded or downloaded recording, the transcript file and everything derived from them are deleted as soon as the report is ready, and also when a run fails or is abandoned. Leftovers older than 2 hours are swept away when the app starts and before each run. The report stays on screen from memory; nothing is stored between sessions and there is no history page.
- Each assessment runs in the background, one per session: a second click, a page redraw or a reload re-attaches to the run in flight (the progress card) instead of starting another or cancelling it.
- The sample recordings, transcripts and frames are not in this repository.

## Demo quota and keys

The hosted demo uses a shared key for a small, fixed number of AI-assisted assessments in total, then asks for the user's own key. A user's key is held in the browser session only and never stored or logged. Without a key, or once the quota is used up, the rules-based grade and evidence still appear. The counter lives in `work/usage.json`, so it resets when the container is redeployed; the real cap is the spend limit set in the provider's console.

## Accuracy on the ten labelled samples

**The grade comes from the rules and gates only.** The AI's four soft scores are shown as a second opinion from the transcript, with a note when they would have given a different grade; they do not change the grade. That was decided from the comparison below (output of `python -m scripts.evaluate --llm --fresh`). The "Rules + AI" column is the experiment in which the AI's scores were counted; it can be rerun with `AI_AFFECTS_GRADE=true`. The AI review saw only name-redacted excerpts and measurements, never the grade. No threshold was changed after seeing the AI results. Details are in `docs/findings.md`.

| Sample | Label | Rules only | Rules + AI | AI scores (intro, new joiners, tone, conclusion) |
|---|---|---|---|---|
| B472_2026-08-24 | Excellent | Excellent | Average (-2) | 3, 1, 2, 2 |
| B491_2026-06-29 | Excellent | Excellent | Good (-1) | 3, 3, 2, 3 |
| B435_2026-07-25 | Good | Good | Poor (-2) | 3, 1, 2, 1 |
| B552_2026-09-02 | Good | Good | Average (-1) | 1, 1, 2, 3 |
| B435_2026-08-28 | Average | Average | Average | 3, 1, 2, 3 |
| B516_2026-09-03 | Average | Average | Average | 2, 1, 2, 3 |
| B482_2026-09-02 | Poor | Poor | Poor | 1, 1, 2, 3 |
| B558_2026-09-05 | Poor | Good (+2) | Average (+1) | 4, not scored, 3, 1 |
| B392_2026-09-02 | Poor | Poor | Poor | 2, 1, 3, 3 |
| B441_2026-08-26 | Poor | Poor | Poor | 1, 1, 2, 1 |
| **Exact / within one grade** | | **9 of 10 / 9 of 10** | **5 of 10 / 8 of 10** | |

Rules only misses one class whose faults are soft qualities the wording does not show: B558 (weak introduction and conclusion, low energy). The "Rules only" column is the current rule set; the "Rules + AI" column is from the earlier experiment, when rules only stood at 8 of 10 (B552 was then Excellent, one grade high), and was not rerun.
With the AI's scores counted, B558 improves by one grade, but four good or excellent classes are pulled down.

Why the AI does not set the grade: 8 of 10 exact with rules only (at the time of the experiment) against 5 of 10 with the AI's scores; the AI's scores are low and nearly flat (tone 2 of 5 for ten of the twelve recordings, new joiners 1 of 5 for ten of twelve); and tone is judged from a rough transcript without hearing a voice.

Caveat: the comparison favours the rules. They were designed while looking at these ten samples and their labels, while the AI scored blind. The rules' figure is therefore optimistic, and an unseen recording will likely do worse. The latest step from 8 to 9 of 10 is the clearest case: two late rule changes (quick check-ins such as "okay?" no longer count as questions; a bare "I will give" with no homework word scores 3 of 5 for homework, never 5) were made after seeing results on these samples, and the stricter homework option (score 1) gave 6 of 10. See `docs/findings.md`.

## Optional platform transcript (.vtt)

If the recording came with a transcript file, it can be added under the video for more accurate counts of who spoke. The app works fully without one.

- **Used for speaker labels only.** The children's panel (talk share, children who spoke, turns, balance) comes from the transcript's speaker labels instead of the audio estimate. The tutor is the label with the most talk time; every other label is a child. A label is a device or account, so children sharing a device count as one. `children.reliability` becomes "from platform transcript".
- **Everything else is unchanged.** Speech-to-text always runs and the word checks always use our own transcript; audio and video measurements are the same with or without the file.
- **Names.** Speaker names are replaced by Tutor / Child 1, 2... before anything is shown, put in the result, written to the PDF or JSON, or sent to the AI. The names in the labels are also removed from the excerpts the AI reads. The file is deleted with the video.

Results on the ten samples (`python -m scripts.evaluate --vtt`), with no threshold changed:

| Sample | Label | No transcript (default) | Transcript for labels only (current) | Transcript for text and labels (first version, dropped) | Children who spoke (estimate -> labels) |
|---|---|---|---|---|---|
| B472_2026-08-24 | Excellent | Excellent | Excellent | Excellent | 2 -> 6 |
| B491_2026-06-29 | Excellent | Excellent | Excellent | Excellent | 1 -> 8 |
| B435_2026-07-25 | Good | Good | Good | Average (-1) | 2 -> 7 |
| B552_2026-09-02 | Good | Good | Good | Excellent (+1) | 1 -> 4 |
| B435_2026-08-28 | Average | Average | Average | Average | 6 -> 4 |
| B516_2026-09-03 | Average | Average | Average | Good (+1) | 2 -> 5 |
| B482_2026-09-02 | Poor | Poor | Poor | Average (+1) | 3 -> 5 |
| B558_2026-09-05 | Poor | Good (+2) | Good (+2) | Good (+2) | 1 -> 3 |
| B392_2026-09-02 | Poor | Poor | Poor | Poor | 5 -> 5 |
| B441_2026-08-26 | Poor | Poor | Poor | Poor | 2 -> 10 |
| **Exact / within one grade** | | **9 of 10 / 9 of 10** | **9 of 10 / 9 of 10** | **5 of 10 / 9 of 10** | |

- **Labels only (current): 9 of 10 exact, 9 of 10 within one, no grade changes** (first two columns from the current rules; the dropped version's column is from its own run and was not repeated). The children's scores move (shares of counted points shift by up to 0.02) but no sample crosses a band.
- **Text and labels (first version, dropped): 5 of 10 exact.** Three grades moved by one (B435_2026-07-25 Good to Average, B516 Average to Good, B482 Poor to Average). The thresholds for the word checks were set by hand on speech-to-text output, which hears fewer questions, names and praise than a clean transcript, so cleaner text shifted scores across band edges. Rather than fit the same ten samples a second time, the word checks stay on our own speech-to-text and the transcript supplies only what it is clearly better at: who spoke.

## Limitations

- **Ten samples.** The rules, weights and grade bands were designed while looking at the ten samples and their labels, so 9 of 10 is optimistic. Thresholds are round numbers set by hand; three samples sit on or within 0.01 of a band edge, and five of the ten are within 0.025 of one, which the app reports as low confidence.
- **Soft qualities.** The one miss (B558) is a class whose faults (weak rapport, low energy) do not show in the wording. The AI reads only a rough transcript and cannot hear tone, so it does not fix this.
- **The camera check cannot tell "camera off" from "a child is speaking".** The recording shows the active speaker, so a long stretch without the tutor may be a child holding the view. It is a warning with a timestamp, not a cap.
- **Children's numbers are estimates.** Voices are separated from audio alone. The number of children who spoke is under-counted (usually 1-3 found where 4-10 spoke).
- **Transcription is rough** (about 62-64% word agreement with the platform transcripts), so the rules count robust signals, not exact wording.
- **Languages.** Phrase lists cover English, Malayalam and Hindi (native script and common romanised spellings; the tables are in `src/features.py`), and the AI is told to judge the class in whatever language is used and to write in English. **The Malayalam and Hindi phrase tables had no effect on the Malayalam demo:** every count is the same before and after. The local speech-to-text model (`base`) produced no Malayalam script for that recording, only Latin-letter text mixed with fragments in other scripts, so there was nothing for the tables to match. They help only when the transcript has the right script. A class that is not mainly in English gets a notice at the top of the result and low confidence.
- **Conclusion scoring.** The conclusion is scored on how much wrap-up there is in the last five minutes: a goodbye alone scores at most 3 of 5; recap or next-class wording, closing praise, or a goodbye exchange with the group raise it. It still cannot tell a warm ending from a rushed one.
- **Backdrop rule.** Built from a description of one backdrop design; a redesign would need the rule updated.
- **Sampling.** One frame every 20 seconds: shorter events are missed.
- **Name redaction** is heuristic and over-redacts on purpose.
- **Speed and size.** Roughly 1 minute of processing per 4 minutes of video on a laptop CPU. Uploads are limited to 400 MB; larger files (up to 600 MB) go through a link. Drive files must be shared as "Anyone with the link".
- The "not applicable" option and the words-only tone anchors were added after the evaluation run and have not been re-evaluated.

More detail, including the per-sample gate measurements, is in `docs/findings.md`.

## Future direction (not built)

Tutor tracking over weeks, academy dashboards, early warnings for struggling classes, logins and a history of assessments. Closer to hand: judging tone from the audio itself, and re-checking the rules on recordings they were not designed on.
