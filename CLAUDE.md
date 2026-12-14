# CLAUDE.md: Class Quality Assessor (Humaniti AI 24-Hour Build Challenge)

## What we are building

A simple, working, AI-powered app that takes a new online class recording (upload or link), classifies it as **Poor / Average / Good / Excellent**, and explains the grade with specific, timestamped observations. The organiser will test it with one recording we have never seen.

**Deadline: 29 Nov 2026, 8:00 p.m. IST.** Target: finish and submit tonight, within about 3-4 hours. Work fast, keep it simple, but do not drop agreed features.

Scoring: AI assessment quality 35%, problem-solving and use of AI 30%, working app and code quality 25%, clarity of approach 10%.

## Product angle

Think like the academy owner: every class checked cheaply, tutors coached rather than policed, each child noticed.

1. **Two perspectives:** tutor delivery and children's experience, scored separately, combined into the grade.
2. **Evidence you can check:** every observation has a timestamp and a measurement. The LLM judges; it never invents facts.
3. **Coaching, not a verdict:** two or three timestamped changes that would raise the grade, plus a one-line note in the style of `feedbacks.pdf`.
4. **Cheap and careful with children's data:** measure locally; the LLM sees only short, name-redacted transcript excerpts.
5. **Honest accuracy:** predicted versus labelled grade on the ten samples, misses included, in the README.

**Priority:** a reliable grade with evidence on any unseen recording comes first.

**Out of scope** (README "future direction" only): tutor tracking over weeks, academy dashboards, early warnings, logins, a history of past assessments.

## Hard rules

1. **Recordings are confidential.** `data/` and `work/` stay out of git. Never commit recordings, audio, frames, transcripts or contact sheets. Check `git status` before every commit and stage files by explicit path, never `git add -A`.
2. **Permitted services: no reply yet from the organisers.** Until they confirm, the working assumption is:
   - No video, audio or images ever leave the machine or server.
   - The LLM receives only short transcript excerpts with names replaced by placeholders.
   - The provider is swappable in one place (`src/explain.py`) so we can switch if they name one.
   - State this assumption, and that we asked, in the README and the write-up.
3. **Do not view frames yourself (work blind).** Use numbers only: face-box positions, colour statistics, coarse colour grids. Save contact sheets to `work/` for the user to inspect locally and describe in words.
4. **Limit what you read into context:** measurements and short redacted excerpts, never whole transcripts.
5. **No secrets in the repo.** Keys from environment variables or the host's secret store; `.env.example` only.
6. **No tutor or child names** in code, README, commits, logs or docs. Use batch IDs or folder names.
7. **Ask before** installing system-level software, pushing to GitHub, deploying, or calling any paid API.

## Layout and file ownership

Two Claude Code sessions may work in parallel. Each session edits only the files it owns, unless the user says otherwise.

```
data/                  # recordings, gitignored
work/                  # derived files and caches, gitignored
src/
  extract.py           # [A] ffmpeg / decoding: audio + sampled frames
  transcribe.py        # [A] faster-whisper 'base', cached
  speakers.py          # [A] rough tutor vs child separation
  features.py          # [A] visual + audio + transcript measurements
  rubric.py            # [A] deterministic scoring -> assessment dict
  ingest.py            # [B] upload + link download, validation, cleanup
  redact.py            # [B] names -> placeholders before any LLM call
  explain.py           # [B] LLM layer on selected excerpts
  usage.py             # [B] demo quota counter
  report.py            # [B] PDF + JSON report export
  pipeline.py          # [B] ingest -> A's stages -> explain -> report
app.py                 # [B] Streamlit UI
scripts/               # [A] inventory, batch run, evaluate.py
docs/findings.md       # [A]
docs/ai-interaction-log.md   # both: append only
README.md              # [B] drafts; [A] adds the accuracy table
tests/                 # owner of the module under test
```

**Interface between A and B** (keep these signatures stable; B uses a stub until A's code is ready):

```python
# src/features.py
def compute_features(video_path: str, work_dir: str, progress=None) -> dict: ...
# src/rubric.py
def score(features: dict) -> dict:   # returns the output contract without LLM fields filled
    ...
def apply_judgements(result: dict, judgements: dict) -> dict:  # LLM soft scores -> regraded result
    ...
# src/explain.py (B)
def review(result: dict, segments: list, ...) -> dict:  # includes "judgements": {criterion: {"score": 0-5, "evidence": [{"t", "note"}]}}
    ...
```

## Dataset

Ten graded recordings, two per folder, plus `demo/` (two ungraded files, used as the stand-in for the unseen test). `feedbacks.pdf` has one-line reviewer notes. Recordings come with platform transcripts; use them only as a reference to check our own transcription and speaker separation, never as a requirement of the pipeline, because the test recording may not include one. Update (29 Nov): a platform transcript (.vtt) is an optional input; when given it supplies speaker labels for the children's panel only (speech-to-text always runs and the word checks always use it), with names replaced by Tutor / Child n before anything is stored, shown or sent. The app must work fully without one.

Label mapping: excellent -> Excellent, good -> Good, average -> Average, weak -> Poor, quality issue -> Poor (with a compliance flag).

Classes appear to be groups, not one-to-one ("consider everyone in the class", "new joiners"). Phase 1 confirms. The children's panel must still work with a single child.

## Rubric (draft v1; tune once all ten transcripts are done)

**Tier A: compliance gates.** Failing one caps the grade.
- 8x8 branded background present
- Tutor camera on throughout
- Tutor face visible and adequately lit
- Audio and video clear

**Tier B1: tutor delivery.** Introduction and rapport before teaching; new joiners given time to introduce themselves; questions to children individually by name, everyone included; energetic, pleasant tone; proper conclusion; homework given; bonus for topic videos or activities.

**Tier B2: children's experience.** Children's talk share; number of distinct child speakers; balance of turns (did a few dominate, did quiet ones get a turn); answers getting longer or livelier over time; signs of enjoyment such as laughter or eager answers.

Guidance:
- Transcription agrees with the platform transcripts only about 62-64%. Rely on robust signals (counts of questions and names, talk time, opening length, presence of homework and wrap-up) rather than exact wording.
- The background appears in almost every sample, so it is a gate, not a score.
- Speaker separation is approximate: present B2 numbers as estimates, and lower B2's weight on a recording where separation looks unreliable.
- Accuracy target on the ten samples: most exact, every miss within one grade, never Excellent called Poor or the reverse. Do not overfit thresholds to make all ten match; keep them simple and explainable.
  Current state: 9 of 10 exact; the one miss (B558, labelled Poor, graded Good) is two grades off, so the "within one grade" target is not met.

## Architecture

1. **Local extraction (always runs).** Audio at 16 kHz mono; frames every 10-30 seconds across the whole class; `faster-whisper` model `base` (chosen: ~14x realtime on CPU, `small` gave no accuracy gain); face presence, brightness, background colour statistics, camera-off stretches; audio energy, pitch variation, talk time, silence. Cache every stage in `work/` keyed by file hash.
2. **Deterministic rubric.** Grade, per-criterion scores and timestamped evidence with no API key.
3. **LLM layer on redacted excerpts (behind an on/off switch).** Send only the first ~5 minutes, the last ~5 minutes, and the question stretches, after `redact.py`. Model: `claude-haiku-5-5`. The LLM returns:
   - **Judgements** on four soft criteria, each 0-5 with timestamps from the excerpts: `intro_rapport`, `new_joiner_welcome`, `energy_warmth`, `conclusion`.
   - Coaching points and the reviewer note, citing only timestamps and measurements it was given.
4. **Combining (decided after evaluation).** The grade comes from the rules and gates only. The AI's four soft scores are shown as an "AI second opinion (from transcript only)" with a note when they disagree with the rules; they do not change the grade by default. `apply_judgements` stays in the code behind `AI_AFFECTS_GRADE` (default `false`) so the experiment can be rerun.
   Evidence: on the ten samples, rules only gave 8/10 exact and 9/10 within one; rules + AI scores gave 5/10 and 8/10. The AI scored low and nearly flat (tone 2/5 on ten of twelve, judged from text without hearing a voice; new joiners 1/5 on ten of twelve when none appeared). Caveat: the rules were designed while looking at these samples, the AI scored blind, so the rules' figure is optimistic.
   The AI marks a soft criterion "not applicable" when the excerpts give nothing to judge (for example no new joiner present).

Why: on the samples, rule-based tutor and children scores cluster in a narrow band (about 0.66-0.74) and do not separate the grades; the gates do. The reviewers' notes for non-gated cases (for example B558: weak intro and conclusion, no time for new joiners, low energy) are about soft qualities that need judgement. Measure facts locally; let the AI judge only what needs judgement.

The pipeline returns the same JSON shape with or without the LLM layer and records which layers ran. `scripts/evaluate.py` reports accuracy for both modes (rules only, rules + LLM). Running the LLM on redacted excerpts of the samples is allowed under the working assumption above.

## Input handling

- **Upload:** accept common video formats; show the host's size limit on the page.
- **Link:** Google Drive share links and direct video URLs. Handle Drive's large-file download confirmation. If the file is not shared as "anyone with the link", show a plain message telling the user to change the sharing setting. Unsupported or broken links get a plain explanation, never a stack trace.
- **Cleanup:** delete the downloaded or uploaded video and derived files after processing, and say so on the page.
- One recording at a time. Nothing is stored between sessions; no history page.

## Demo quota and keys

- The hosted app uses our key by default so testers need no setup.
- **10 AI-assisted assessments in total** across the app (global counter, no logins). Do not advertise the limit up front.
- When used up: "The free trial limit for this demo has been reached. Add your own API key to continue." Optional key field in the UI; a user key is used for that session only, never stored or logged.
- With no key or quota, the app still returns the rules-based grade and evidence. Never a dead end.
- Remind the user to set a hard spend limit on the provider dashboard before deploying.

## Output contract

```json
{
  "grade": "Good",
  "confidence": "medium",
  "summary": "",
  "gates": [{"name": "", "passed": true, "evidence": ""}],
  "tutor": {"score": 0, "max": 35, "criteria": [{"name": "", "score": 0, "max": 5, "evidence": [{"t": "00:03:12", "note": ""}]}]},
  "children": {
    "score": 0, "max": 20, "reliability": "estimate",
    "talk_share": 0.0, "distinct_speakers": 0,
    "turn_distribution": [{"speaker": "CHILD_1", "turns": 0, "seconds": 0}],
    "criteria": []
  },
  "strengths": [],
  "coaching_points": [{"t": "00:01:10", "what_happened": "", "try_instead": ""}],
  "reviewer_note": "",
  "meta": {"duration_s": 0, "layers_used": ["local", "rubric", "llm"], "excerpts_sent": 0}
}
```

Observations must be specific: timestamp, what happened, why it counts. No generic praise or criticism.

## UI (agreed design)

Single Streamlit page, top to bottom:
1. Title, one-line description, "Use your own API key" link (opens the key field).
2. Input card: file upload, or paste a link, one "Assess class" button, and step-by-step progress (audio extracted, transcribed, video checked, scored, AI review).
3. Result header: large grade badge, one-sentence summary, duration, confidence, which layers ran, and the three sub-scores (tutor /35, children /20, gates passed of 4).
4. Compliance strip: four gate cards, pass or fail, each with its measurement (for example "Off from 31:40 to 34:05").
5. Two panels side by side: Tutor delivery (each criterion with score, timestamp and note) and Children's experience (labelled as an estimate; talk share, children who spoke, share of turns to the top two; a "who got to talk" bar chart; a line on how responses changed over time).
6. "Three things to coach next": cards with timestamp, what happened, try instead.
7. Reviewer note in the style of `feedbacks.pdf`.
8. Downloads: PDF report and JSON. Privacy note: the recording has been deleted.
9. Footer: "Built for the Humaniti AI Build Challenge". Also add it as the last line of the PDF report.

## Conventions

- Python 3.11+, type hints, small functions, no notebooks in the repo.
- `python -m src.pipeline <path>` runs end to end.
- `scripts/evaluate.py` prints predicted versus labelled grade for all samples; rerun after every rubric change and copy the latest table into the README.
- Small commits with clear messages, staged by explicit path.

## AI interaction history (submission requirement)

After each meaningful step, append to `docs/ai-interaction-log.md`: timestamp, which session (A or B), the user's prompt lightly cleaned, a 2-4 line summary of what you did and decided, anything that failed. Redact names, emails, keys and personal paths. Final submission is one PDF under 10 MB.

## Deliverables

1. Hosted app link
2. GitHub repo with README: how to run, approach, data-handling assumption, accuracy table, limitations, future direction
3. AI interaction history, one PDF under 10 MB
4. Explanation of at most 300 words: approach and why, what worked or failed, limitations
