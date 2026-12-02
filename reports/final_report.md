# Final report: detecting goals-of-care documentation in MIMIC-III with local LLMs (Milestone 1)

*Pilot study, fall 2026. Written 2026-11-28 (r0 baseline added 2026-12-01) from the aggregate
reports in `reports/` and the decision log in `CLAUDE.md` §3.6.*

## Summary

- **Question.** Can small, locally run open-weight LLMs tell whether a MIMIC-III clinical note
  documents a goals-of-care (GOC) conversation?
- **Selected config.** llama3.1:8b, zero-shot, chosen on a 30-note dev set and frozen before
  any test scoring.
- **Test result (100 physician-labeled notes, 20 GOC).** The model finds almost every GOC note
  (sensitivity **0.95**, 95% CI 0.76–0.99) but over-calls `yes`: PPV **0.34** (0.23–0.47),
  specificity **0.54** (0.43–0.64), F1 **0.50**. On the less enriched test_a set: sensitivity
  0.89, PPV 0.42, specificity 0.73, F1 0.57.
- **Few-shot (secondary).** llama3.1 with
  4 synthetic examples was **comparable** to zero-shot on every set (combined McNemar p = 0.36),
  with point estimates slightly lower (F1 0.44).
- **Untuned baseline.** The r0 prompts, written before any dev tuning, scored combined F1
  **0.45** (zero-shot) and **0.44** (few-shot), vs 0.50 and 0.44 after tuning. Tuning removed
  9 zero-shot false positives but did not fix the over-calling, so the gain on test is small.
- **Main error.** False positives on notes that *mention* GOC-related things (comfort-care
  orders, code status, planned or held family meetings, updates) without documenting a GOC
  conversation. Misses are rare.
- **Implication.** The config works as a **high-recall screen**, but about two of every three
  `yes` calls would be wrong at test-set prevalence. Dev scores (F1 0.84)
  were optimistic.

## 1. Question and definition

MIMIC-III has no GOC labels, so we built a labeled sample, tuned prompts on a development set,
and scored the frozen prompts once on held-out test sets.

**Operational definition.** A note contains documented GOC communication if it records an
**interaction** between clinician(s) and the **patient and/or family or surrogate**, in which
**goals, values, prognosis, or preferences for future treatment in serious illness** were
discussed. Clinicians include physicians, nursing, social work, case management and chaplaincy.

| Case | Label |
|---|---|
| `Code status: DNR` with no documented discussion | no |
| "Palliative care consulted" | no |
| "Will hold family meeting tomorrow" | no |
| Clinicians discussing among themselves | no |
| "Per outpatient oncologist, goals previously discussed" (secondhand) | yes |

## 2. Data and sampling

**Cohort.** Adult admissions meeting any of: in-hospital death, discharge to hospice, death
within 365 days of discharge, or ICD-9 V66.7 (palliative care). Restricted to admissions with
≥1 `Nursing` note (a documentation-period marker): **2,609 admissions, 2,083 patients**.

**Candidate notes.** Physician, General, Social Work, Consult and Discharge summary notes, with
empty notes and exact duplicates within an admission removed: **61,841 notes** (Physician 88%).
Nursing and Case Management notes are excluded.

**Screening cues.** A list of 19 phrases in 4 families (discussion, transitions,
surrogates / documents, values) split the pool into `cues_present` (15,082, 24.4%) and
`cues_missing` (46,759). The cues are a **sampling tool only** and are never evaluated as a
method.

| Set | n | Gold yes | How it was drawn | Labeled by |
|---|---|---|---|---|
| **test_a** | 50 | 9 | 35 `cues_present` (quota by note type) + 15 `cues_missing` (random) | One physician |
| **test_b** | 50 | 11 | `strong` notes only: ≥2 cue families **and** charted ≤7 days before in-hospital death or hospice discharge | Same physician |
| **dev** | 30 | 8 | 21 `cues_present` + 9 `cues_missing` | 5 team members, 6 notes each |
| Few-shot examples | 3–16 per round | — | Hand-written synthetic notes | — |

- test_b was added because test_a had too few positives to estimate sensitivity.
- At most one note per patient across all three sets, so no patient appears twice.
- Labeling was blind: random order, no stratum, cues or model output shown. One question per
  note: yes / no / unsure.
- Note types: test_a Physician 37 · General 6 · Discharge summary 4 · Social Work 3; test_b
  Physician 32 · Discharge summary 6 · General 6 · Social Work 6.
- The sample is **positive-heavy by design**. Its positive rate does not describe MIMIC-III.

## 3. Methods

- **Models** (Ollama 0.40.12, Q4, local inference on USC CARC Discovery A100 GPUs; no note text
  left the user's machine or owner-only CARC directory): llama3.1:8b, qwen3:8b (thinking off),
  gemma3:4b.
- **Strategies.** Zero-shot (system prompt + note) and few-shot (the same plus synthetic example
  notes as earlier turns).
- **Output.** Structured JSON: an evidence quote (or null) and `goc_present` yes / no.
- **Decoding.** Temperature 0, fixed seed, at most 400 output tokens, whole notes with no
  chunking (`num_ctx` 16384 for the test runs).
- **Evaluation.**
  - Sensitivity, PPV, specificity with 95% Wilson CIs; F1 as a point estimate. Accuracy is not
    reported.
  - Human `unsure` and failed model calls count as `no`. No test label was `unsure`.
  - Exact McNemar test for paired comparisons (Holm-adjusted when there are several pairs).
    Configs are called "comparable" unless p < 0.05.
  - Every quote is checked for an exact match in the note. **Grounded recall** = gold-yes notes
    the model called yes with a verified quote ÷ all gold-yes notes.

## 4. Dev tuning (5 rounds)

Each round is one prompt version run on all 30 dev notes; all rounds are kept. F1 by round
(primary rule; full tables in `reports/rounds_dev.md`):

| Config | r0 | r1 | r2 | r3 | r4 |
|---|---|---|---|---|---|
| **llama3.1 zero-shot** | 0.61 | 0.70 | **0.84** | 0.84 | 0.84 |
| llama3.1 few-shot | 0.67 | 0.80 | 0.67 | 0.75 | NA (all `no`) |
| qwen3 few-shot | 0.64 | 0.67 | 0.67 | 0.67 | 0.48 |
| qwen3 zero-shot | 0.57 | 0.57 | 0.59 | 0.59 | 0.59 |
| gemma3 few-shot | 0.42 | 0.42 | 0.56 | 0.44 | 0.43 |
| gemma3 zero-shot | 0.43 | 0.42 | 0.43 | 0.43 | 0.43 |

What changed:
- **r0** baseline definition and edge-case rules.
- **r1** rules from error triage: comfort-care orders count like code status; a planned meeting
  with a family update is `no`; the quote must be the sentence describing the conversation.
- **r2** a two-test system prompt written by the team: (A) a conversation with patient / family / proxy
  happened, (B) it had content. Plus 9 always-no and 3 yes patterns. Few-shot got 16 examples.
- **r3** the r2 prompt with the 4 r1 examples.
- **r4** the r2 prompt with 5 long physician-written examples (and a larger context).

Findings:
- The main dev error was false positives, almost all in `cues_present` notes.
- gemma3:4b said `yes` to almost every note and was significantly worse than every 8B config in
  r0 (Holm p 0.004–0.031).
- llama3.1 few-shot was unstable across example sets, ending with `no` on all 30 notes in r4
  (cause not identified).
- **Selection (2026-11-23).** llama3.1 zero-shot (r2 prompt `98dca2eeac05`): dev F1 0.84,
  sensitivity 1.00, PPV 0.73, specificity 0.86. It was formally tied with the qwen3 configs
  (Holm p = 0.086), so this was a choice on point estimates, not a proven winner.

## 5. Test results

### 5.1 Primary: llama3.1 zero-shot

| Set | n (gold yes) | TP / FP / FN / TN | Sensitivity | PPV | Specificity | F1 | Grounded recall |
|---|---|---|---|---|---|---|---|
| test_a | 50 (9) | 8 / 11 / 1 / 30 | 0.89 (0.57–0.98) | 0.42 (0.23–0.64) | 0.73 (0.58–0.84) | 0.57 | 0.67 (0.35–0.88) |
| test_b | 50 (11) | 11 / 26 / 0 / 13 | 1.00 (0.74–1.00) | 0.30 (0.17–0.46) | 0.33 (0.21–0.49) | 0.46 | 0.55 (0.28–0.79) |
| **combined** | 100 (20) | 19 / 37 / 1 / 43 | **0.95 (0.76–0.99)** | **0.34 (0.23–0.47)** | **0.54 (0.43–0.64)** | **0.50** | 0.60 (0.39–0.78) |

- By stratum (test_a): `cues_missing` 15/15 correct `no` (no positives there); `cues_present`
  sensitivity 0.89, specificity 0.58, with all 11 false positives.
- Quotes on `yes` answers: 42 of 56 verified word for word in the note.
- One failed call (test_b; output hit the 400-token limit; gold `no`), scored as `no` per the
  rules.
- test_b is enriched and cue-rich, so its PPV is not comparable with test_a's, and its
  sensitivity is probably optimistic.

### 5.2 Secondary: llama3.1 few-shot (r3, 4 synthetic examples)

Same system prompt as zero-shot, so differences come from the examples alone.

| Set | TP / FP / FN / TN | Sensitivity | PPV | Specificity | F1 | McNemar (only zero-shot right / only few-shot right) |
|---|---|---|---|---|---|---|
| test_a | 8 / 11 / 1 / 30 | 0.89 (0.57–0.98) | 0.42 (0.23–0.64) | 0.73 (0.58–0.84) | 0.57 | 4 / 4, p = 1.00 |
| test_b | 9 / 29 / 2 / 10 | 0.82 (0.52–0.95) | 0.24 (0.13–0.39) | 0.26 (0.15–0.41) | 0.37 | 8 / 3, p = 0.23 |
| combined | 17 / 40 / 3 / 40 | 0.85 (0.64–0.95) | 0.30 (0.20–0.43) | 0.50 (0.39–0.61) | 0.44 | 12 / 7, p = 0.36 |

- **Comparable** to zero-shot on every set. On test_a the totals are identical, though 8 notes
  differ (4 each way).
- Grounded recall combined 0.65 (0.43–0.82) vs 0.60; quotes verified on `yes` 43 / 57. No
  failed calls.

### 5.3 Baseline: untuned r0 prompts

To see whether the dev prompt tuning carried over to test, llama3.1 was also run with the r0
prompts (dev round 0, before any tuning): zero-shot `6a3991073695`, and few-shot `c13e3a72a57a`
with 3 synthetic examples. Same notes and settings as above (`num_ctx` 16384); no failed calls.
The comparison is descriptive: no McNemar test is run against r0.

Combined (100 notes, 20 gold yes):

| Config | TP / FP / FN / TN | Sensitivity | PPV | Specificity | F1 | Grounded recall |
|---|---|---|---|---|---|---|
| zero-shot **r0** | 19 / 46 / 1 / 34 | 0.95 (0.76–0.99) | 0.29 (0.20–0.41) | 0.42 (0.32–0.53) | 0.45 | 0.75 (0.53–0.89) |
| zero-shot r2 (selected) | 19 / 37 / 1 / 43 | 0.95 (0.76–0.99) | 0.34 (0.23–0.47) | 0.54 (0.43–0.64) | 0.50 | 0.60 (0.39–0.78) |
| few-shot **r0** | 17 / 40 / 3 / 40 | 0.85 (0.64–0.95) | 0.30 (0.20–0.43) | 0.50 (0.39–0.61) | 0.44 | 0.50 (0.30–0.70) |
| few-shot r3 | 17 / 40 / 3 / 40 | 0.85 (0.64–0.95) | 0.30 (0.20–0.43) | 0.50 (0.39–0.61) | 0.44 | 0.65 (0.43–0.82) |

F1 by set, r0 → tuned:

| Config | test_a | test_b | combined | dev |
|---|---|---|---|---|
| zero-shot (r0 → r2) | 0.55 → 0.57 | 0.38 → 0.46 | 0.45 → 0.50 | 0.61 → 0.84 |
| few-shot (r0 → r3) | 0.48 → 0.57 | 0.42 → 0.37 | 0.44 → 0.44 | 0.67 → 0.75 |

- **Zero-shot.** Tuning removed 9 false positives (46 → 37) and found the same 19 positives:
  specificity 0.42 → 0.54. The confidence intervals overlap.
- **Few-shot.** The combined totals are identical, but they come from different notes: r3 is
  better on test_a and r0 is better on test_b.
- **Over-calling was there from the start.** r0 made 65 (zero-shot) and 57 (few-shot) `yes`
  calls for 20 gold positives.
- **Quotes.** Zero-shot r0 has higher grounded recall than r2 (0.75 vs 0.60; quotes verified on
  `yes` 55 / 65). On dev too, verified quotes fell after r1 required the quote to be the sentence
  that describes the conversation.

### 5.4 Where the configs disagree

| Set | Error | Both configs | Few-shot only | Zero-shot only |
|---|---|---|---|---|
| test_a | FP | 7 | 4 (Physician 3, Discharge summary 1) | 4 (Physician 4) |
| test_a | FN | 1 | 0 | 0 |
| test_b | FP | 23 | 6 (Discharge summary 3, Physician 2, General 1) | 3 (Physician 3) |
| test_b | FN | 0 | 2 (Social Work 2) | 0 |

- Most errors are shared (30 false positives made by both), so they come from the shared
  system prompt, not the examples.
- Few-shot's extra errors fall on non-Physician notes, unlike its short, physician-style
  examples. Its 2 misses are Social Work notes. One hypothesis: the "hard no" example (comfort
  orders + update + planned meeting) taught the model to reject notes with those features even
  when a real conversation is also documented. It is untested: no note text was inspected.

## 6. Interpretation

- **High recall, low precision.** 56 `yes` calls for 20 gold positives. The model reliably
  notices GOC-related content, but does not reliably separate a documented conversation from
  orders, status lines, plans and updates. This is the distinction the r1–r2 prompt rules
  target, and it held on dev better than on test.
- **Dev was optimistic.** Dev F1 0.84 vs test_a 0.57. Dev had only 8 positives and was used
  for five rounds of tuning.
- **Prompt tuning helped little on test.** Zero-shot F1 rose from 0.61 to 0.84 on dev (r0 → r2)
  but only from 0.45 to 0.50 on test, through fewer false positives (46 → 37). Few-shot did not
  change on combined. Most of the dev gain was fitted to the 30 dev notes, and the main error
  (over-calling `yes`) survived tuning.
- **Practical use.** Useful as a screen: a `no` is usually right (1 missed positive in 100
  notes), and `yes` calls mark candidates for human review. A `yes` alone is noisy (PPV ≈
  0.3–0.4 here), so prevalence estimated from model calls would be inflated unless corrected.
- **Few-shot did not help.** With 4 synthetic examples, llama3.1 was no better than zero-shot
  and less stable on dev. Likely reasons:
  - *The examples did not carry over to other note types.* They are short, physician-style
    synthetic notes. Few-shot's extra errors fell on other types (3 discharge summaries and 1
    General note among its false positives; both of its misses were Social Work notes), while
    on Physician notes the two configs were about even.
  - *llama3.1 few-shot is unstable when the examples change.* Its dev F1 went 0.67, 0.80, 0.67,
    0.75, then `no` on every note in r4. A config that swings this much with its examples is
    unlikely to beat a steady zero-shot baseline.
  - *Too little data to choose the examples.* The r3 examples were picked on 30 dev notes with
    8 positives, so the set that looked best there may not generalize.
  - *Hypothesis (untested): the examples teach surface features, not the rule.* With only 4
    examples, the model may copy their wording instead of learning to tell a documented
    conversation from an order, status line or plan.
  - *Hypothesis (untested): the examples are much shorter than real notes.* Real notes can run to
    several thousand tokens (the longest few-shot test prompt was about 7.7k tokens). Short
    examples may not show how to find the one sentence that describes a conversation inside a
    long note.

## 7. Limitations

- **Small samples.** 100 test notes and 20 positives give wide intervals; McNemar has little
  power (it could not separate zero-shot from few-shot).
- **One gold labeler.** No inter-rater agreement, no adjudication, no human evidence spans.
- **Enriched test_b.** Its positives are cue-rich by construction, so sensitivity on test_b and
  combined is likely optimistic for GOC written in less explicit language.
- **Small models only.** 4B–8B parameters, Q4 quantization.

## 8. Future work

- **Larger local models.** e.g. qwen3:14b, gemma3:27b / qwen3:32b, llama3.1 / 3.3:70b (the last
  needs an 80 GB GPU and is several times slower per note).
- **A fresh, larger test set** with more positives, ideally with a second labeler, before
  claiming one method beats another.
- **Prompting.** A two-step design (extract the sentence describing a conversation, then judge
  it); qwen3 with thinking on; examples that cover discharge summaries and social work notes.

## Sources

- Test results: `reports/results_test_a.md`, `results_test_b.md`, `results_combined.md`
  (from `eval_*.json`).
- Dev rounds: `reports/rounds_dev.md` and `reports/rounds/dev_r0` … `dev_r4`.
- Sampling yield: `reports/yield_report.json`. Profiling: `reports/profile.json`.
- Design and decisions: `CLAUDE.md` (§3 study design, §3.6 decision log, §4 pipeline).
- Prompt hashes: zero-shot `98dca2eeac05`, few-shot r3 `152a46a1e633`; r0 baseline zero-shot
  `6a3991073695`, few-shot `c13e3a72a57a`. CARC test jobs: few-shot 14943319 / 14943320.
