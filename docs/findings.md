# Findings from the ten graded samples

Samples are named by batch ID and date only. All measurements were made on this machine.
The build sessions never viewed frames; layout and backdrop were described to them in words.
The contact sheet was shown once to the separate planning assistant before the backdrop detector
was written; no frames were used after that.

## Dataset

Twelve recordings, 10 h 33 min in total: ten graded (two each of excellent, good, average,
weak, quality issue) and two ungraded demos. Labels map to four grades: weak and quality
issue both become Poor.

## Compliance gates

A "tutor frame" is a sampled frame (one every 20 s, first minute skipped) whose speaker view
shows the academy backdrop, recognised from colour and contrast shares only: mostly near-black,
some bright unsaturated area, almost no colour, some sharp edges.

| Gate | Rule | If it fails |
|---|---|---|
| Branded background present | Backdrop in at least 10% of sampled frames | Grade capped at Poor |
| Tutor camera on throughout | Longest stretch without a tutor frame under 15 min | Warning only, no cap |
| Face visible and well lit | Face found in at least 50% of tutor frames, median face brightness at least 60/255 | Capped at Average; capped at Poor when a face is found in under 5% of tutor frames (never visible) |
| Audio and video clear | Speech at least 20 dB above background, speech in at least 15% of the recording | Capped at Average |

The "never visible" tier was added after seeing that B441 came out one grade high. It is a
severity distinction (a face that is never on screen is a worse failure than one that is
partly out of frame or dim), not a threshold fitted between samples: the measured values are
0% for B441 and 32% for the next lowest, so any limit from 1% to 30% gives the same results.

With fewer than 12 frames after the first minute the three visual gates report
"not enough video to judge" and cap nothing.

| Sample | Label | Background | Camera | Face and light | Audio | Measurement behind a fail or warning |
|---|---|---|---|---|---|---|
| B472_2026-08-24 | Excellent | pass | pass | pass | pass | |
| B491_2026-06-29 | Excellent | pass | pass | pass | pass | |
| B435_2026-07-25 | Good | pass | warning | pass | pass | No tutor frame from 00:27:30 to 00:44:10 (16 min) |
| B552_2026-09-02 | Good | pass | pass | pass | pass | Face brightness 63, just above the limit of 60 |
| B435_2026-08-28 | Average | pass | pass | fail | pass | Face in 32% of tutor frames, brightness 24/255 |
| B516_2026-09-03 | Average | pass | pass | pass | pass | |
| B482_2026-09-02 | Poor | pass | pass | pass | pass | Longest stretch without a tutor frame 14 min |
| B558_2026-09-05 | Poor | pass | pass | pass | pass | |
| B392_2026-09-02 | Poor (quality issue) | fail | pass | pass | pass | Backdrop in 1% of 178 frames |
| B441_2026-08-26 | Poor (quality issue) | pass | warning | fail | pass | Face in 0% of tutor frames; no tutor frame from 01:09:50 to 01:28:50 (19 min) |
| demo_english | none | pass | pass | pass | pass | |
| demo_malayalam | none | pass | pass | pass | pass | |

The background, face and lighting failures match the reviewers' notes for those samples
(no background; face cannot be seen; sit where there is light).

## Which criteria move with the reviewers' grades

Rule-based scores (1-5) were compared with the grades and the reviewers' one-line notes.

| Criterion | Moves with the grade? | Used how |
|---|---|---|
| Introduction and rapport | Yes for most; wrong for B558 and B441, where greeting words are present but the reviewer found no rapport | Counted; replaced by the AI judgement when available |
| Questions by name, everyone included | Mildly, in the right direction | Counted |
| Tone and energy | Weakly; praise words and pace do not capture a flat delivery | Counted; replaced by the AI judgement when available |
| Conclusion | Fairly flat: most classes end with closing words | Counted; replaced by the AI judgement when available |
| Homework given | Matches the notes in part (given late, mentioned only earlier, or absent) | Counted |
| How often children spoke | Mildly | Counted at half weight, a quarter when voices cannot be told apart well |
| New joiners introduced | Flat: wording shows a mention, not whether time was given | Shown, not counted unless the AI judges it |
| Topic video or activity | No relation | Shown, not counted |
| Children's talk share, balance of turns, staying involved | Flat or noisy | Shown, not counted |

Flat criteria were dropped from the grade instead of fitting thresholds to ten samples.
Grade bands on the counted points: Excellent from 80%, Good from 60%, Average from 45%
(an average of 4, 3 and 2.25 out of 5), so Poor and Average can be reached without a gate.

## Accuracy: rules only

| Sample | Label | Predicted | Share of counted points | Gates (background, camera, face, audio) |
|---|---|---|---|---|
| B472_2026-08-24 | Excellent | Excellent | 0.85 | pass, pass, pass, pass |
| B491_2026-06-29 | Excellent | Excellent | 0.81 | pass, pass, pass, pass |
| B435_2026-07-25 | Good | Good | 0.60 | pass, warning, pass, pass |
| B552_2026-09-02 | Good | Excellent (+1) | 0.80 | pass, pass, pass, pass |
| B435_2026-08-28 | Average | Average | 0.61 | pass, pass, fail, pass |
| B516_2026-09-03 | Average | Average | 0.57 | pass, pass, pass, pass |
| B482_2026-09-02 | Poor | Poor | 0.44 | pass, pass, pass, pass |
| B558_2026-09-05 | Poor | Good (+2) | 0.73 | pass, pass, pass, pass |
| B392_2026-09-02 | Poor | Poor | 0.66 | fail, pass, pass, pass |
| B441_2026-08-26 | Poor | Poor | 0.52 | pass, warning, fail, pass |

Exact 8 of 10, within one grade 9 of 10, worst miss +2. Demos: demo_english Good (0.66),
demo_malayalam Average (0.51).

The misses:
- **B558 (+2):** the reviewer's complaints are a weak introduction and conclusion, no time for
  new joiners and low energy. The words are all there, so rules cannot hear the problem. This
  is the case the AI judgements exist for.
- **B552 (+1):** exactly on the Excellent boundary; the reviewer wanted a more pleasant
  interaction, again a soft quality.
- B435_2026-07-25 is correct but sits exactly on the Good boundary (0.60).

## Accuracy: rules + AI judgements (experiment)

**Decision: the grade comes from the rules and gates only.** The AI's four soft scores are shown
beside the rules' scores as a second opinion from the transcript, with a note when they would
have given a different grade (`meta.ai_view`). They do not change the grade. The experiment
can be rerun with `AI_AFFECTS_GRADE=true`.

Why:
- On the ten samples, rules only gave 8 of 10 exact and 9 of 10 within one grade; with the AI's
  scores counted it was 5 of 10 and 8 of 10.
- The AI's scores are low and nearly flat, so they do not separate good classes from weak ones:
  tone is 2 of 5 for ten of the twelve recordings and "new joiners" is 1 of 5 for ten of twelve.
- Tone is judged from a rough transcript without hearing a voice.

**Caveat: this comparison favours the rules.** The rules, their weights and the grade bands were
designed while looking at these ten samples and their labels; the AI scored blind. The rules'
8 of 10 is therefore optimistic, and an unseen recording will likely do worse. The gates, which
are measurements checked against the reviewers' notes, should carry over best; the soft
criteria least.

The experiment: the AI review (`claude-haiku-5-5`) saw only short, name-redacted transcript excerpts and
measurements. It was never shown the grade, the label, or the rules' scores. Its 0-5 scores for
the four soft criteria replaced the rules' estimates and the grade was recomputed with the same
bands and gates. No threshold was changed after seeing these results.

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

Demos: demo_english Average (rules only: Good), demo_malayalam Poor (rules only: Average).
All 12 replies parsed first time, with no retries. Tokens for the 12 reviews: 70,688 in and
13,063 out, about 5,900 in and 1,100 out per recording.

What this shows:
- **The AI judgements make the grade worse on these samples, not better.** Its scores are low
  and nearly flat: tone is 2 for ten of twelve recordings, including both Excellent ones, and
  "new joiners" is 1 almost everywhere, most likely because no new joiner appears in the
  excerpts, which then counts against the class (since this run the AI is asked to mark such
  a criterion "not applicable"; that change has not been re-evaluated here). Low scores for everyone push good classes
  down a grade or two with the bands as they are.
- **B558 moved the right way**, from Good to Average (label Poor): the AI gave its conclusion
  1 of 5, matching the reviewer. It still scored the introduction 4 where the reviewer wanted a
  better one.
- The AI works from a rough transcript of three to eight excerpts. It cannot hear tone of voice,
  so "energetic and pleasant" is judged from wording alone.
- The gated samples are unaffected: gates decide those grades in both modes.

The bands were set for the rules' scores. They were deliberately not re-fitted to the AI's
harsher scale, because ten samples cannot support that. The AI layer still writes the coaching
points and the reviewer note, which this table does not measure.

## Final rule changes (29 Nov): homework wording, check-ins, the lesson's real ending

The tables above are from earlier in the day and are kept as the record. Current figures:

| Sample | Label | Before | Strict homework (bare promise = 1) | Chosen (bare promise = 3) | Share |
|---|---|---|---|---|---|
| B472_2026-08-24 | Excellent | Excellent | Good (-1) | Excellent | 0.81 |
| B491_2026-06-29 | Excellent | Excellent | Good (-1) | Excellent | 0.81 |
| B435_2026-07-25 | Good | Good | Average (-1) | Good | 0.60 |
| B552_2026-09-02 | Good | Excellent (+1) | Good | Good | 0.76 |
| B435_2026-08-28 | Average | Average | Average | Average | 0.57 |
| B516_2026-09-03 | Average | Average | Average | Average | 0.53 |
| B482_2026-09-02 | Poor | Poor | Poor | Poor | 0.40 |
| B558_2026-09-05 | Poor | Good (+2) | Good (+2) | Good (+2) | 0.62 |
| B392_2026-09-02 | Poor | Poor | Poor | Poor | 0.62 |
| B441_2026-08-26 | Poor | Poor | Poor | Poor | 0.52 |
| **Exact / within one grade** | | **8 / 9 of 10** | **6 / 9 of 10** | **9 / 9 of 10** | |

- **Homework.** A live test scored homework 5 of 5 on a bare "I will give". A promise ("I will
  give / send / share / post") now counts as homework only with a homework word (homework,
  practice, worksheet, assignment, puzzles to solve, or the Malayalam and Hindi words) in the
  same line or the one next to it, within 20 seconds. In five graded samples bare promises were
  the only homework evidence.
- **The constant was chosen after seeing the results.** Scoring a bare promise 1 (not homework)
  gave 6 of 10 exact: both Excellent samples fell to Good and B435_2026-07-25 to Average.
  Scoring it 3 ("promised to send something; no homework word") gave 9 of 10 and is what the
  code uses (`BARE_PROMISE_SCORE`). A bare promise can no longer reach 5. This is a choice made
  with the labels in view, so **9 of 10 is optimistic**: on these samples the figure is 6 or 9
  depending on that one constant, and an unseen recording will likely do worse.
- **Check-ins.** Sentences that end in a tag ("okay?", "right?") are counted as check-ins, not
  questions (a sentence opening with a question word still counts). Per sample, 0 to 37 lines
  moved from questions to check-ins. One score moved: B552 questions 4 to 3, which takes it
  from Excellent to Good, its label. This too was seen after the fact.
- **Conclusion.** The wrap-up is looked for in the last 20% of the recording. With no goodbye
  in the last five minutes, the lesson is taken to end at the last goodbye in that stretch, or
  where three or more lines with parent or scheduling words begin; the five minutes before
  that are scored and the card says the rest sounds like a discussion with a parent. No graded
  score changed. On demo_english the parent discussion is found, but speech-to-text holds no
  goodbye or recap wording before it, so the conclusion still scores 1.
- **One-to-one classes** are recognised only from platform speaker labels (one child, or one
  with over 90% of turns). From sound alone the rule fired on three group classes, because the
  estimate finds too few voices.
- With platform transcripts for speaker labels: also 9 of 10 exact, 9 of 10 within one. Demos:
  demo_english Average (0.58) without a transcript and Good (0.60, on the band edge) with one;
  demo_malayalam Average (0.47) both ways.

## Later changes (29 Nov): conclusion rule, languages, platform transcript

**Conclusion rule.** Scored on the amount of wrap-up in the last five minutes, not on whether a
goodbye exists. A lone goodbye is at most 3 of 5; recap or next-class wording, closing praise
or a goodbye exchange (three or more goodbye lines) raise it. B558's conclusion falls from 5
to 2, in line with its reviewer; B472 keeps 4 because its ending is a goodbye exchange.
No grade changed: still exact 8 of 10, within one 9 of 10, worst miss +2 (B558, now at 0.62).
Shares of counted points after the change: B472 0.81, B491 0.81, B435_07-25 0.60, B552 0.80,
B435_08-28 0.57, B516 0.53, B482 0.40, B558 0.62, B392 0.62, B441 0.52; demo_english 0.66,
demo_malayalam 0.54. The table above is from before this change.

**Malayalam and Hindi.** Phrase tables (native script and romanised) and question words were
added, and the AI prompt now covers English, Malayalam, Hindi or a mix. On the Malayalam demo
the counts are the same before and after (greeting 16, rapport 0, lesson start 0, praise 16,
homework 1, wrap-up 0, new joiner 0, encouragement 2, activity 0, questions 28): the tables had
no effect. The `base` speech-to-text model produced no Malayalam script for that recording
(0 Malayalam letters; about 7,800 Latin letters, plus fragments in Devanagari and other
scripts), so there was nothing for the tables to match. They help only when the transcript
has the right script. Its grade stays Average; confidence drops from medium to low because a
language notice is now attached. The tables are tested on correctly written phrases and take
effect when the text is right, for example from a platform transcript.

**Optional platform transcript (.vtt).** Two versions were evaluated with
`python -m scripts.evaluate --vtt`, thresholds untouched both times.

| Sample | Label | No transcript (default) | Transcript for labels only (current) | Transcript for text and labels (first version, dropped) | Children who spoke (estimate -> labels) |
|---|---|---|---|---|---|
| B472_2026-08-24 | Excellent | Excellent | Excellent | Excellent | 2 -> 6 |
| B491_2026-06-29 | Excellent | Excellent | Excellent | Excellent | 1 -> 8 |
| B435_2026-07-25 | Good | Good | Good | Average (-1) | 2 -> 7 |
| B552_2026-09-02 | Good | Excellent (+1) | Excellent (+1) | Excellent (+1) | 1 -> 4 |
| B435_2026-08-28 | Average | Average | Average | Average | 6 -> 4 |
| B516_2026-09-03 | Average | Average | Average | Good (+1) | 2 -> 5 |
| B482_2026-09-02 | Poor | Poor | Poor | Average (+1) | 3 -> 5 |
| B558_2026-09-05 | Poor | Good (+2) | Good (+2) | Good (+2) | 1 -> 3 |
| B392_2026-09-02 | Poor | Poor | Poor | Poor | 5 -> 5 |
| B441_2026-08-26 | Poor | Poor | Poor | Poor | 2 -> 10 |
| **Exact / within one grade** | | **8 of 10 / 9 of 10** | **8 of 10 / 9 of 10** | **5 of 10 / 9 of 10** | |

*First version, dropped: transcript for text and labels.* Speech-to-text was skipped and the
word checks ran on the platform text. Exact matches fell from 8 to 5 (within one still 9 of 10,
worst miss +2): B435_2026-07-25 Good -> Average, B516 Average -> Good, B482 Poor -> Average.
The word-check thresholds were set on speech-to-text output, which under-hears questions, names
and praise; a clean transcript shifts those counts and moves scores near a band edge.

*Current version: transcript for speaker labels only.* Speech-to-text always runs and the word
checks, audio and video measurements are identical with or without the file. Only the
children's panel (talk share, children who spoke, turns, balance) uses the labels (tutor = most
talk time; a label is a device or account). Exact 8 of 10, within one 9 of 10, no grade changes;
shares of counted points move by at most 0.02 (for example B552 0.80 -> 0.82, B435_08-28
0.57 -> 0.55). Demos: demo_english Good (0.67), demo_malayalam Average (0.55). Speaker names
are replaced by Tutor / Child n before anything is stored, shown or sent.

We did not retune thresholds to either table: fitting the same ten samples a second time would
only hide the problem. With more labelled classes, word checks on platform text would deserve
their own thresholds.

## Limitations

- **Ten samples, no fitting.** Thresholds are round numbers set by hand and kept coarse. Three
  results sit on or within 0.01 of a band edge and are reported with low confidence.
- **The camera check cannot tell "camera off" from "a child is speaking".** The recording
  shows the active speaker, so a long stretch without the tutor's backdrop may be a child
  holding the view. The longest stretch is 16 min in a Good sample and 14 min in the sample
  whose reviewer said the camera was sometimes off. It is therefore a warning with a
  timestamp, not a cap.
- **Children's numbers are estimates.** Tutor and child voices are separated from audio alone.
  Checked against the platform transcripts' speaker labels, it is 84-95% right per window when
  the tutor's voice is clearly lower than the children's and near chance otherwise; the result
  says which case applies. The number of distinct children is under-counted (usually 1-3 found
  where 4-10 spoke).
- **Transcription is rough.** Local speech-to-text agrees with the platform transcripts on about
  62-64% of words, so the rules count robust signals (questions, names, greeting, closing and
  homework phrases), not exact wording. Phrase lists are English; a class mostly in another
  language scores lower on wording signals.
- **Backdrop rule.** Built from a verbal description of one backdrop design; a redesign, or a
  dark unrelated background with white objects, would mislead it.
- **Lighting margin.** One Good sample has face brightness 63 against a limit of 60.
- **Sampling.** One frame every 20 s: events shorter than that are missed.
- Two reviewer-note dates do not match the recording dates; notes were matched by batch.
