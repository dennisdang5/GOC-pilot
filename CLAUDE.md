# CLAUDE.md — GOC Detection in MIMIC-III (Pilot)

**What this project is.** We test whether small, locally run open-weight LLMs can tell when a
MIMIC-III clinical note documents a **goals-of-care (GOC) conversation**. MIMIC-III has no GOC
labels, so we build our own: a physician labels a test set and team members label a dev set. We
tune prompts on dev and score the frozen prompts once on test. (Silver-labeling the unlabeled
pool was dropped from the pilot on 2026-11-28, §3.6.)

**Where things stand:** data prep, sampling, labeling, the LLM pipeline and evaluation are all
built. Dev is being tuned in **rounds** (one prompt version each, all kept): see
[`reports/rounds_dev.md`](reports/rounds_dev.md). Rounds r0–r4 are scored, and dev tuning is
over. **llama3.1 zero-shot** is the selected config, and it has been scored on test (§5). llama3.1
**few-shot (r3 prompts)** was added on 2026-11-26 as a secondary test comparison (§3.6) and was
scored on 2026-11-28: comparable to zero-shot (combined McNemar p = 0.36). The untuned **r0
prompts** were scored on test as a descriptive baseline on 2026-12-01 (combined F1 0.45
zero-shot, 0.44 few-shot). **The pilot is complete**: the write-up is
[`reports/final_report.md`](reports/final_report.md).

---

## 1. ⛔ Data handling rules (read first, no exceptions)

MIMIC-III is governed by the PhysioNet Credentialed Health Data Use Agreement (DUA). The DUA bans
sharing the data with third parties, **including through APIs**. Claude Code is an API.

**Claude must NEVER:**
- `Read`, `cat`, `head`, `tail`, `less`, or otherwise load any file under `data/` into the
  conversation.
- Run a command, or write code, whose terminal output includes note text.
- Put note text into exception messages, logs, or assertion messages. Log `ROW_ID`s instead.
- Print `str(e)` from DuckDB or CSV errors, because they can contain the raw CSV line. Print only
  the exception class name and the table or file involved.
- Echo, quote, or paraphrase note text that appears anywhere.
- Send note text to a hosted model API.
- Build any export that packages note text for sending to someone.

**Working pattern.** Claude writes code → Claude or the user runs it → only **aggregates** come
back into the conversation: counts, rates, precision / recall, confusion matrices, schema errors,
ROW_IDs.

**Debugging against text** uses synthetic notes only:
- `tests/fixtures/synthetic_notes.jsonl`: hand-written fake notes, safe to read (not created
  yet; format in §5).
- Synthetic strings inside tests.
- When a real note fails in an instructive way, the user writes a synthetic note that reproduces
  the pattern.
- If a task seems to need real note text, stop and say so.

**Also enforced:**
- `data/` is gitignored. Notebook outputs are stripped before commit (`nbstripout`).
- Labeling runs locally in the Streamlit app (localhost only, telemetry off). No Google Sheets,
  Airtable, or hosted labeling tools.
- Each labeler uses **their own** PhysioNet download. The PhysioNet FAQ says: "Sharing data within
  teams or classes is not permitted."
  - Only **ID-only** assignment files go out to labelers.
  - Only **text-free** label files come back.
- All LLM inference uses **locally deployed open-weight models** (Ollama, or vLLM via WSL), run on
  the user's own machine or on USC CARC Discovery in the user's owner-only directory
  (`docs/carc.md`). Only the 4 derived parquets the runner needs go to CARC.
- The GitHub repos are **private** and stay private. `reports/` holds exact MIMIC aggregate
  counts, some of them below 10.

---

## 2. Working agreements

- **Every design choice goes to the user first**, with options, trade-offs and a recommendation.
  Code is written only after approval. Purely mechanical defaults may be taken, but say so.
- Concepts before code: explain, confirm, then implement. Small verified steps, not large modules.
- When the data looks wrong, say so rather than coding around it.
- **Ask before committing or pushing.**

---

## 3. Study design

**Goal.** Find out whether local LLMs can identify GOC documentation in MIMIC-III notes,
validated against a small physician-labeled gold standard.

**Scope: Milestone 1 only.** Develop and evaluate an LLM-based approach to identify GOC
conversations, using the small human-labeled sets for development and evaluation.
Out of scope for the pilot (don't build unless asked):
- silver labeling of the unlabeled pool (former Stage 6; dropped 2026-11-28, §3.6),
- component-level content / comprehensiveness (former Milestone 2),
- keyword-baseline comparison,
- trade-off analysis.

### 3.1 Note sets

| Set | n | Labeled by | Purpose |
|---|---|---|---|
| **Test** (`test_a`) | 50 | Physician only (single expert) | All reported numbers. Touched **once**. |
| **Test supplement** (`test_b`) | 50 | Physician only | Enriched for positives (added 2026-10-26). Same freeze as test_a. |
| **Dev** | 30 | 5 members × 6 notes, one labeler per note | Prompt tuning and error inspection. |
| **Few-shot examples** | ~6 | Synthetic (hand-written) | In-prompt demonstrations. Can never leak into test. |
| **Unlabeled pool** | everything else (~61.8k) | — | Not used in the pilot (silver labeling dropped 2026-11-28). |

Test_a, test_b and dev are disjoint, and no patient appears in more than one of them.
"**Combined**" means test_a + test_b, scored together.

### 3.2 Sampling strata

A **stratum** is the sampling group a note was drawn from. It steers sampling only; **it is not a
label**.

- **cues_present / cues_missing.** One screening phrase list (the **cues**, §4.2) decides this. A
  note that matches any cue is cues_present.
  - Test_a: 35 cues_present + 15 cues_missing. Dev: 21 + 9.
- **strong** (test_b only). The physician labeled only 9/50 test_a notes yes, too few positives to
  estimate sensitivity. test_b adds 50 notes that are:
  - **≥2 cue families** (a cue family is a group of related cues: discussion · transition ·
    surrogate · values), AND
  - charted **≤7 days before** in-hospital death or hospice discharge.
  - Code: `src/sampling/strong.py`.

Sampling rules:
- The design is positive-heavy on purpose. **Never report the raw positive rate as
  representative of MIMIC.**
- The stratum is hidden during labeling. It is kept for analysis, e.g. how much real GOC sits in
  cues_missing.
- **No sampling weights.** All metrics are reported unweighted on the sample, with per-stratum
  breakdowns. The pilot does not estimate pool-level prevalence (silver labeling was dropped),
  and test is never re-weighted to estimate it.

### 3.3 Labeling

**Operational definition:**
> A note contains documented GOC communication if it records an **interaction** between clinician(s)
> and the **patient and/or family or surrogate**, in which **goals, values, prognosis, or
> preferences for future treatment in serious illness** were discussed.

"Clinician" includes physicians, nursing, social work, case management and chaplaincy.

Labelers answer **one question per note: GOC present? yes / no / unsure** (`unsure` is stored as
`unclear`). There is no evidence quote, reason or confidence. This form replaced an earlier
"three tests" form with required evidence, to cut labeling effort.

| Case | Label |
|---|---|
| `Code status: DNR` with no documented discussion | no |
| "Palliative care consulted" | no |
| "Will hold family meeting tomorrow" | no |
| Clinicians discussing among themselves | no |
| "Per outpatient oncologist, goals previously discussed" (secondhand) | **yes** |

**Label schema** (`src/labeling/schema.py`). Each save writes one JSON line, and the latest save
per `row_id` wins:
```json
{
  "row_id": 0,
  "assignment": "test_physician | test_physician_b | dev_A .. dev_E",
  "goc_present": "yes | no | unclear",
  "annotator": "initials",
  "labeled_at": "ISO-8601 UTC"
}
```

Labelers work **blind**: no model output, keyword hits or stratum visible, and notes in randomized
order.

### 3.4 Evaluation rules

**Metrics**
- Pilot framing. Report **95% Wilson CIs** on every proportion. (A Wilson interval is a confidence
  interval for a proportion that stays sensible with small counts.)
- **Primary metrics: sensitivity, PPV, F1, specificity.** Never headline accuracy: the sample is
  negative-heavy, so an all-`no` model would score high accuracy with sensitivity 0.
- Report **test_a, test_b and combined** separately, each with per-stratum breakdowns. test_b is
  enriched, so its PPV is not comparable to test_a's.

**Comparing models**
- Don't claim one model beats another unless **McNemar's test** supports it. McNemar compares two
  models on the same notes, using only the notes where exactly one of them is right. Otherwise,
  call the models comparable.

**Scoring variants**
- `unclear` is collapsed to `no` for all metrics. This is the **primary** analysis.
- **exclude_unclear** is a sensitivity analysis that drops notes labeled `unclear`. Models answer
  yes / no only (user decision 2026-10-28), so this removes only notes that humans labeled
  `unclear`.

**Test freeze**
- **The test sets are frozen.** No scoring, error inspection or peeking until prompts are frozen
  on dev.
- Whoever tunes prompts must not open `labels/test_physician_*` in the labeling repo until then.

**Independence and fairness**
- **The screening regex (`src/sampling/`) is a sampling tool, never a method under evaluation.**
  `src/eval/` must not import it (`tests/test_eval_independence.py` enforces this).
- Every LLM evidence span is checked for exact (whitespace-normalized) presence in the source
  note. Report the verification rate per model, and **grounded recall** (gold-yes notes found
  with a verified span ÷ gold yes, §4.5).
- `[** **]` de-identification placeholders are handled identically for every method.

### 3.5 Limitations to report

- Results describe `'Nursing'`-period admissions only (see the cohort rule, §4.1), not all of
  MIMIC-III.
- Only the 5 kept note types are covered. GOC documented only in nursing or case-management notes
  is out of scope.
- test_b positives are cue-rich by construction. Sensitivity on test_b (and on the combined set)
  is likely optimistic compared with GOC documented in less explicit language.
- The test gold standard is one physician's labels: no human κ, no adjudication, no reliability
  estimate. There are no human evidence spans, so a gold label can only be audited by re-reading
  the note.

### 3.6 Decision log: documented deviations

- **2026-10-26, test_b design.** The `strong` rule was chosen from aggregate yes counts on dev
  **and test_a** labels (`reports/yield_report.json`). This is a user-approved deviation from the
  test freeze, for sampling design only. Only aggregate yes counts by stratum / category / cue were
  inspected: no ROW_IDs, no text, no model output. The regex is not under evaluation. Labeled
  yield of the chosen rule: 8/16.
- **2026-11-06, dev label revisions.** After dev was scored and the model outputs seen, the user
  re-read the 2 dev notes labeled `unclear` and resolved them: ROW_ID 408701 (dev_E) → yes, and
  ROW_ID 654562 (dev_B) → no. The change was appended to the original labelers' files
  (`dev_E_NS.jsonl`, `dev_B_WB.jsonl`) **with the original labelers' initials**, at the user's
  choice, so this entry is the only record that the user made the change. The original `unclear`
  lines remain as history (the latest line wins). Dev only: no test labels were opened. Dev then
  had 9 yes · 21 no · 0 unclear (superseded by the 2026-11-11 entry).
- **2026-11-11, dev label revisions (after r1).** During the r1 triage, after seeing r0 and r1
  model output, the user re-read dev notes in the triage viewer and judged that the original
  labelers had misapplied the operational definition.
  - no → yes: ROW_IDs 331421 (dev_E), 47191 (dev_E) and 412387 (dev_C). Most configs had called
    them yes (FPs in 4–6 of 6 configs).
  - yes → no: ROW_IDs 688565, 561002 and 359096 (dev_B), and 400657 (dev_E). These were the r1
    false negatives, re-read so that the review went both ways.
  - ROW_ID 1784 (dev_A) was re-checked and kept as no.
  - The changes were appended to the original labelers' files (`dev_B_WB.jsonl`,
    `dev_C_JG.jsonl`, `dev_E_NS.jsonl`) **under the user's initials DD** (user decision). The
    original lines remain as history.
  - r0 and r1 were re-scored with `--rescore`. Dev only: no test labels were opened. Dev now has
    **8 yes · 22 no · 0 unclear**, and all 8 positives are in `cues_present`.
  - Caveat: these revisions were made after seeing model output, so dev scores are optimistic.
    The review covered the r1 FPs that were called yes by many configs and all the r1 FNs, not
    every dev note.
- **2026-11-19, strict variant replaced by grounded recall.** The strict rule (a `yes` without a
  verified span counts as `no`; kept on 2026-11-11) rewarded bad quotes: a wrong `yes` with an
  unverified quote became a correct `no`. gemma3 few-shot scored higher under strict F1 than under
  primary F1 in all four dev rounds (r3: 0.67 vs 0.44). Strict PPV / specificity / F1 were
  dropped from reports. Grounded recall (= the old strict sensitivity) and the verified-quote
  counts remain. Decided on dev aggregates only, before the freeze and before any test scoring.
- **2026-11-23, test config selected and frozen; `num_ctx` back to 16384.** After scoring r4,
  the user chose **llama3.1:8b zero-shot** (prompt `98dca2eeac05`, identical in r2 / r3 / r4)
  as the only config for the test sets.
  - Basis: dev point estimates (F1 0.84, sens 1.00, PPV 0.73, spec 0.86). It is formally tied
    with the qwen3 configs on dev (Holm p = 0.086), so this is a choice, not a proven winner.
  - The test run is limited to this one config, so no `--pair`s are named and no model
    comparison is claimed on test. The 2026-11-09 rule that gemma3:4b "stays in all runs and
    results" now applies to dev only.
  - `num_ctx` 32768 → 16384, so test runs at the setting every dev prediction of this prompt was
    made with. The r4 few-shot predictions were made at 32768 and cannot be reproduced at 16384
    (most r4 few-shot prompts would be refused as `truncated`).
  - `FROZEN` records only the zero-shot hash (`--freeze zero_shot`). Few-shot is refused on test
    sets. `fewshot.jsonl` stays at r4's version, unused on test.
  - Decided on dev aggregates only; no test label or prediction had been opened.
- **2026-11-26, llama3.1 few-shot (r3) added to the test sets, after zero-shot was scored.**
  The user wanted to compare zero-shot with few-shot on test. This is a deviation from the
  2026-11-23 single-config freeze: it was decided **after the zero-shot test results had been
  seen** (combined F1 0.50, sens 0.95, PPV 0.34).
  - Round chosen on dev aggregates only: **r3 few-shot** (`152a46a1e633`, dev F1 0.75). r1
    (dev F1 0.80, one FP fewer) was rejected because its system prompt differs from the frozen
    zero-shot. r3 shares the zero-shot system / user prompt (`98dca2eeac05`), so a test
    difference comes from the 4 examples alone. r3 ran at `num_ctx` 16384 on dev, the current
    setting; all test notes fit (max estimate 11.2k + 400).
  - Live `fewshot.jsonl` reset from r4 to the r3 file; FROZEN re-written with
    `--freeze zero_shot few_shot` (zero-shot hash unchanged; first frozen
    2026-11-24T01:28:35Z). `tests/test_rounds.py` now checks the live prompts against FROZEN
    instead of the newest round.
  - The McNemar pair `llama3.1-8b_zero_shot` vs `llama3.1-8b_few_shot` was named before the
    few-shot test run. The zero-shot-only test reports were committed first (`bdace5a`).
  - **llama3.1 zero-shot stays the selected (primary) config.** Few-shot on test is a secondary
    comparison and must not be used to re-select the config for Stage 6 without saying so.
  - The zero-shot `truncated` prediction on test_b (ROW_ID 473790, output hit `num_predict`;
    gold no) was kept and scored as `no` (user decision).
- **2026-11-28, silver labeling (Stage 6) dropped from the pilot.** User decision after both
  test runs were scored. The pilot ends at evaluation; the unlabeled pool is not labeled and no
  pool-level prevalence is estimated. `src/weak/` stays empty. Removed from
  `reports/final_report.md` (`a6f0742`).
- **2026-11-30, r0 baseline added to the test sets, after both test runs were scored.** The user
  wants the untuned r0 prompts as a baseline, to show whether the prompt engineering (r0 → r2 /
  r3) improved test results. This is a deviation from the freeze, decided **after the zero-shot
  and few-shot test results had been seen**.
  - Configs: llama3.1:8b **zero-shot r0** (`6a3991073695`) and **few-shot r0** (`c13e3a72a57a`,
    3 synthetic examples), from the snapshot `src/llm/prompt_rounds/r0/`. The r0 prompts are
    unchanged since 2026-10-29 (before any tuning), so their test numbers are still honest
    estimates of r0; only the decision to run them is post hoc.
  - `num_ctx` 16384 (user decision), the same as the frozen configs, so only the prompt
    differs. (r0 ran at 12288 on dev.) All test notes fit: r0 few-shot is shorter than the r2
    few-shot prompt (max 13.9k + 400 on test_b).
  - **Descriptive only** (user decision): sensitivity, PPV, specificity, F1 and grounded recall
    side by side. No McNemar pair is named for r0, so no "better / worse" claim against r0.
    The existing named pair (zero-shot vs few-shot) is kept.
  - The r0 numbers are reported whatever they show.
  - Scored 2026-12-01 (`445351b`). The reports (`results_*.md`, `final_report.md` §5.3) leave
    out the post-hoc caveat (user decision 2026-12-01); this entry is the record of it.
  - Mechanism: `FROZEN["baseline_r0"]` (`run.py --freeze-round r0`), `run.py --prompt-round r0`,
    separate prediction files `llama3.1-8b_{strategy}_r0_{set}.jsonl` → configs
    `llama3.1-8b_{strategy}_r0` in eval (§4.4).

---

## 4. Pipeline (ask before changing any decision here)

```
MIMIC CSVs → Parquet → cohort → candidate notes → strata → test/dev samples
           → labeling (local app) → LLM predictions (CARC) → evaluation
```
(Silver labels of the unlabeled pool were the planned last stage; dropped 2026-11-28, §3.6.)
See `ARCHITECTURE.md` for module contracts.

### 4.1 Stage 1 · Data preparation (done)

| Step | File | Output | Result |
|---|---|---|---|
| Scaffold | dirs, `.gitignore`, `pyproject.toml`, nbstripout | — | done |
| CSV → Parquet | `src/ingest/load.py` | `data/parquet/<table>.parquet` | noteevents **2,083,180** ✅ · admissions 58,976 · patients 46,520 · diagnoses_icd 651,047 |
| Profile | `src/ingest/profile.py` | `reports/profile.json` | exact category / discharge-location literals · V667 = 1,020 adm · DEATHTIME = 5,854 · ISERROR = 1 for 886 notes, NULL otherwise (no 0s) |
| Cohort | `src/cohort/build.py` | `data/derived/cohort.parquet` | 14,379 any-reason → **2,609** with a `'Nursing'` note → 2,609 adults · 2,083 patients |
| Candidates | `src/cohort/candidates.py` | `data/derived/candidates.parquet` | 64,809 → −0 empty → −2,968 exact dups → **61,841 notes** · 2,607 adm · 2,081 patients |

**Cohort.** An admission qualifies if it matches ANY of these (OR, not AND):
- `ADMISSIONS.DEATHTIME IS NOT NULL` (898)
- `ADMISSIONS.DISCHARGE_LOCATION ILIKE '%HOSPICE%'` (120)
- `PATIENTS.DOD <= ADMISSIONS.DISCHTIME + INTERVAL 365 DAY` (2,565; 1,550 as the sole reason).
  Uses `PATIENTS.DOD` (hospital + SSN merged).
- `DIAGNOSES_ICD.ICD9_CODE = 'V667'` (196)

Further cohort rules:
- Adults only: `date_sub('year', DOB, ADMITTIME) >= 18`.
- Keep **all** qualifying admissions per patient. Patient overlap is handled at sampling.
- **Restricted to admissions with ≥1 `'Nursing'` note** (`COALESCE(ISERROR, 0) = 0`).
  - This is only a **documentation-period marker**. `'Nursing'` and `'Nursing/other'` almost
    never co-occur (87 of ~43.9k admissions), and Physician / Social Work / General / Consult
    notes exist almost only in `'Nursing'` admissions.
  - Nursing notes themselves are **not** candidates.
- Output columns: `SUBJECT_ID, HADM_ID, ADMITTIME, died_in_hosp, hospice_dc, died_365d, v667`.

**Candidate notes:**
- **Categories kept** (exact literals; trailing spaces matter): `'Physician '`, `'General'`,
  `'Social Work'`, `'Consult'`, `'Discharge summary'`.
- Excluded on purpose: `'Nursing'`, `'Case Management '` (user decision 2026-10-15) and
  `'Nursing/other'`.
- Drop empty notes. Remove **exact** duplicate TEXT within an admission, keeping the lowest
  `ROW_ID`. Near-duplicates are deferred.
- Keep discharge-summary addenda (102), identified by the `DESCRIPTION` column.
- Keep long notes whole, with `n_chars`. Truncation / chunking is decided at the LLM step.
- No chart-time filter. TEXT is stored unmodified.
- Output columns: `ROW_ID, SUBJECT_ID, HADM_ID, CATEGORY, DESCRIPTION, CHARTDATE, CHARTTIME,
  n_chars, TEXT`.

Pool shape:
- Physician 54,213 (88%) · General 3,886 · Discharge summary 2,649 · Social Work 1,039 ·
  Consult 54.
- Notes per admission: median 12 (p90 55, max 437).
- 351 patients have ≥2 admissions (max 24).
- Longest note: 53,169 chars (a discharge summary).

### 4.2 Stage 2 · Sampling (done, frozen)

**Cue list** (`src/sampling/cues.py`, 19 cues, case-insensitive, negation ignored), by family:
- **Discussion:** family meeting · goals of care / GOC · discussed code status / DNR / DNI /
  prognosis / goals · end of life · quality of life
- **Transitions:** comfort care / measures / CMO · hospice · palliative · withdraw(al of)
  care / support · redirect(ion of) care
- **Surrogates and documents:**
  - HCP / health care proxy, **only after a talk verb** (spoke with, updated, called...).
    A bare HCP mention mostly just names the proxy.
  - advance directive · MOLST / POLST
- **Values** (direction-neutral language, required): important to him/her/them · matters most ·
  hopes to · wants to be able to · would not want · wishes
- **Not cues** (template headings, measured only): bare `code status` (81% of notes),
  `full code` (56%), `DNR` (22%), `DNI` (14%).
- New phrases are added only with user approval, after measuring them with
  `src/sampling/cue_frequency.py` (→ `reports/cue_frequency.json`).

**Strata** (`src/sampling/strata.py` → `data/derived/strata.parquet`, no text):
- cues_present **15,082 (24.4%)** / cues_missing **46,759**.
- cues_present by category: Physician 12,620 · Discharge summary 1,116 · General 854 ·
  Social Work 486 · Consult 6. That's 1,634 admissions / 1,491 patients.

**Test_a + dev draw** (`src/sampling/draw.py`, seed **20261016**) →
`data/derived/test_sample.parquet` (50) and `dev_sample.parquet` (30):

| | Physician | Discharge summary | General | Social Work | cues_missing (simple random) |
|---|---|---|---|---|---|
| Test cues_present quota | 25 | 4 | 3 | 3 | 15 (drew Phys 12 · Gen 3) |
| Dev cues_present quota | 15 | 2 | 2 | 2 | 9 (drew Phys 9) |

- Consult is skipped (too rare).
- At most **1 note per patient across test + dev**. Test is drawn first, then its patients are
  removed before dev.
- No length filter.
- Columns: `ROW_ID, SUBJECT_ID, HADM_ID, CATEGORY, stratum, n_chars, label_order`.
- `draw.py` refuses to overwrite existing samples.

**test_b draw** (`src/sampling/draw_supplement.py`, seed **20261026**) →
`data/derived/test_b_sample.parquet` (50, `stratum = 'strong'`):
- A yield diagnostic came first: `src/sampling/yield_report.py ../GOC-labeler/labels` →
  `reports/yield_report.json` (counts only). On dev + test_a, yes / n was:
  - cues_present 16/56 · cues_missing 1/24
  - Physician + cue 8/40 · non-Physician + cue 8/16
  - ≥2 families 9/19 · ≥3 families 5/5
  - ≤7 d before end event 13/37 (>7 d 1/12)
  - **≥2 families AND ≤7 d: 8/16** (chosen)
- End event = `DEATHTIME`, else `DISCHTIME` if discharged to hospice. Days = CHARTDATE → end date
  (≤7, can be negative).
- Strong pool: 2,594 notes; 2,341 / 630 patients after excluding test + dev patients.
- Quotas: Physician 32 · Discharge summary 6 · General 6 · Social Work 6. 1 note per patient,
  0 patient overlap with test + dev. Refuses to overwrite.

### 4.3 Stage 3 · Labeling (all sets labeled)

**Assignments** (`src/labeling/assign.py` → `data/assignments/`):
- `test_physician` (50: Phys 37 · Gen 6 · DS 4 · SW 3) and `dev_A` … `dev_E` (6 each).
- `test_physician_b` (50: Phys 32 · DS 6 · Gen 6 · SW 6), written when `test_b_sample` exists.
- Existing assignment files are skipped, never overwritten.
- Columns: `ROW_ID, CATEGORY, n_chars, label_order`. Stratum and cues are dropped.

**App** (`src/labeling/app.py`, Streamlit, localhost):
- On first run, converts the labeler's own NOTEEVENTS download.
- Checks that every ROW_ID exists with matching `n_chars`. Mismatches block labeling.
- One yes / no / unsure question per note (no timing).
- Labelers can go back and change answers. The sidebar shows saved answers, and unsaved changes
  are flagged.
- Writes append-only `<assignment>_<INITIALS>.jsonl`.

**Collect** (`src/labeling/collect.py [LABELS_DIR]`): validates returned files and reports
coverage.

**Member guide:** `docs/labeling.md`.

**Labeling repo:** github.com/dennisdang5/GOC-labeler (**private**), cloned at `../GOC-labeler`.
- `python -m src.labeling.export_kit ../GOC-labeler` copies over:
  - the app, the README (from `docs/labeling.md`), `.gitignore` and requirements,
  - ID-only `assignments/*.csv`,
  - a `.labeling-kit` marker. With the marker present, the app uses `assignments/` and
    `labels/` at the repo root.
- **This repo is the source of truth.** Never edit code in the labeling repo; re-export and push
  instead. The export never touches `labels/`.
- Labelers push only their own `labels/<assignment>_<INITIALS>.jsonl`.
- To collect: `git pull` there, then `python -m src.labeling.collect ../GOC-labeler/labels`.

### 4.4 Stage 4 · LLM pipeline (built 2026-10-28; dev run done, prompts not frozen)

A **config** is one model + one prompting strategy, e.g. `qwen3-8b_few_shot`. There are 6.

Decisions (user-approved 2026-10-28):
- **Models** (Ollama 0.40.12, all Q4, 100% GPU): `llama3.1:8b`, `qwen3:8b` (sent
  `think: false`), `gemma3:4b`. The installed `llama3` and `gemma2:2b` are not used.
- **Strategies:** `zero_shot` and `few_shot`.
  - Both share `src/llm/prompts/system.txt` (definition + edge-case table) and `user.txt`.
  - Few-shot adds **synthetic** examples (`src/llm/fewshot.jsonl`) as prior user / assistant
    turns: 3 in r0, 4 in r1, **16** (6 yes, 10 no; written by the user) in r2 (2026-11-11),
    the 4 r1 examples again in r3 (2026-11-19), and **5** new ones (4 yes, 1 no; written by a
    physician, supplied by the user) in r4 (2026-11-20).
- **Output** (`src/llm/schema.py`): Ollama structured output (JSON schema), validated with
  pydantic. Fields in order: `evidence_span` (verbatim quote or null) → `goc_present`
  (`yes | no`, no `unclear`).
- **Decoding:** temperature 0, seed 20261028, `num_predict` 400, `num_ctx` **16384** on every
  call. It was 12288 for r0 and r1, and 16384 for r2 and r3 (raised 2026-11-11, because the
  16-example few-shot prompt would not fit 5 test notes at 12288). It was 32768 for r4 only
  (2026-11-20, for the long r4 examples), then set back to 16384 for the test run (user decision
  2026-11-23, §3.6).
- **Context:** whole notes, no chunking.
  - Before sending, the prompt length is estimated at 2.5 chars/token. A note that might not fit
    is not sent (error `truncated`).
  - All dev / test_a / test_b notes fit under both strategies. With the r2 prompts, the
    largest estimates at the conservative 2.5 chars/token are:
    - zero-shot: dev 6.2k · test_a 8.7k · test_b 9.9k;
    - few-shot: dev 10.2k · test_a 12.7k · test_b 13.9k;
    - plus 400 output tokens, against a context of 16,384.
  - With the r4 prompts (checked 2026-11-20): zero-shot unchanged; few-shot dev 18.4k ·
    test_a 20.9k · test_b 22.1k, plus 400 output tokens, against 32,768. All notes fit.
- **Transport:** `requests` → `localhost:11434/api/chat` (no `ollama` package).
- **Hardware (user decision 2026-10-28):** all runs on **CARC Discovery, `gpu` partition, A100**
  (`slurm/run_llm.sbatch`), using Ollama 0.40.12 with model IDs pinned in `slurm/models.txt`.
  - This followed hard power-offs on the local RTX 3070.
  - Use one GPU type for every set.
  - Partial local dev predictions are not mixed with CARC ones; dev was rerun from scratch there.
- **Test-set guard:** `--set test_a | test_b` is refused unless `src/llm/prompts/FROZEN` holds
  that strategy's current prompt hash. `python -m src.llm.run --freeze STRATEGY [...]` records
  only the named strategies; a strategy left out is always refused. Frozen 2026-11-23 with
  `--freeze zero_shot`; re-frozen 2026-11-26 with `--freeze zero_shot few_shot` (r3 prompts,
  §3.6). `metrics.py` applies the same check to every strategy that has prediction files on the
  test set. "combined" is assembled in eval, not run.
- **Baseline rounds on test** (2026-11-30, §3.6): `run.py --freeze-round rN` adds
  `FROZEN["baseline_rN"]` (both strategies, checked against the registry; `--freeze` keeps it).
  `run.py --prompt-round rN` (test sets only) builds the prompts from `src/llm/prompt_rounds/rN/`
  and writes `{model}_{strategy}_rN_{set}.jsonl`, so they never mix with the frozen config's
  file. In eval the config is `{model}_{strategy}_rN`, checked against `baseline_rN`.
  `src/llm/prompts.py` functions take an optional `prompt_dir` for this. `baseline_r0` was
  added 2026-11-30.
- `slurm/run_llm.sbatch SET [MODELS] [STRATEGIES] [PROMPT_ROUND]`: optional model / strategy
  lists (default all 3 × 2) and a baseline round. The test runs use `llama3.1:8b zero_shot`
  (done), `llama3.1:8b few_shot` (done) and the r0 baseline `llama3.1:8b "zero_shot few_shot" r0`
  (done).

Files:
- `src/llm/run.py --model M --strategy S --set dev [--limit N]` →
  `data/predictions/{model}_{strategy}_{set}.jsonl` (append-only, latest per ROW_ID wins,
  resumable), plus raw replies in `data/predictions/raw/{stem}/{prompt_hash}/`.
  - Resume skips only notes whose latest prediction is error-free **and** has the current prompt
    hash, so a prompt change reruns every note into the same file; older lines stay as history
    (user decision 2026-11-09). Raw replies from the first round sit directly under `{stem}/`.
  - Errors: `parse`, `truncated` (pre-check, or `done_reason = length`).
  - Prints counts, latency, error types and ROW_IDs only.
- `src/llm/validate.py [FILES]`: per-file n, errors, spans and % spans verified
  (whitespace-normalized, case-sensitive exact substring; filled at run time).
- `src/llm/notes.py`: set → ROW_IDs → TEXT, in memory only.
- Speed: ~2–3 s per note once loaded, so a dev run of 6 configs takes ~10 min.

### 4.5 Stage 5 · Evaluation (built 2026-10-29; dev scored)

- `src/eval/metrics.py --set dev | test_a | test_b | combined [--labels DIR] [--pair A B ...]`
  writes, for test sets:
  - `reports/eval_{set}.json` (aggregates),
  - `reports/errors_{set}_{config}.csv` (FP / FN ROW_IDs only; gitignored by `*.csv`).
  - Dev is scored per round instead (see "Prompt-tuning rounds" below).
- `src/eval/report_md.py --set SET [--round rN]` renders that JSON as markdown (no ROW_IDs):
  `reports/results_{set}.md` for test sets, `reports/rounds/dev_rN/results.md` for dev.
  - A hand-written block between `<!-- summary:start -->` and `<!-- summary:end -->` in the
    existing file is kept verbatim under the title on re-render. The script prints a reminder
    when it keeps one.
  - Each dev round's `results.md` uses it for a hand-written Findings + Takeaways summary.
    Update it by hand after scoring a round.
  - For dev, the run line under the title is generated from the round registry: round, run date,
    CARC job, GPU, prompt hashes and what changed. Label revisions and re-scores are not noted
    there; they go in the decision log (§3.6).
  - Table headers read "sensitivity (recall)" and "PPV (precision)" (same metrics, no extra
    columns).

Decisions (user-approved 2026-10-29):
- Gold comes from `../GOC-labeler/labels` via `read_labels`, opening only that set's label files.
  Stratum comes from the sample parquets (`src.llm.notes.SAMPLES`), never `src/sampling/`.
- Scoring variants:
  - **primary**: `unclear` → no.
  - **exclude_unclear**: notes with gold `unclear` dropped.
  - When a set has no gold `unclear` (dev, since 2026-11-06), `report_md.py` omits the unclear
    rule, unclear counts and the exclude_unclear section. They still appear for sets that have
    any.
- **Grounded recall** (replaced the `strict` variant, user decision 2026-11-19, §3.6): gold-yes
  notes the model called yes with a verified span ÷ all gold-yes notes, with a Wilson CI. It is
  shown in the evidence-spans table next to the verified / given counts. A bad quote can only
  lower it. r0–r3 eval.json files still hold `strict`; `metrics.grounded_recall()` reads its
  sensitivity (the same number), so they are not re-scored. Their results.md files (with
  "About F1 strict" paragraphs) are kept as history.
- Failed predictions (`parse`, `truncated`) → no, with a failure count per config.
  `num_predict` stays 400.
- Sensitivity, PPV and specificity with Wilson 95% CIs. F1 is a point estimate only (default
  taken). Undefined metrics are `NA`, never 0.
- Per-stratum and (for combined) per-part breakdowns. Strata with <5 gold positives are flagged.
- Spans are reported separately for `yes` and `no` answers (verified / given).
- Exact McNemar on per-note correctness, Holm-adjusted (Holm corrects p-values for testing many
  pairs).
  - Dev: all pairs, exploratory.
  - Test sets: only the pairs named with `--pair`, chosen before the test run. With the single
    frozen config (2026-11-23) there are none.
- Test sets are refused until `FROZEN` exists. A missing gold label or prediction stops the run.
- A config whose latest predictions come from more than one prompt hash (e.g. an unfinished
  rerun) stops the run, listing the hashes and note counts (user decision 2026-11-09).
- Tests: `tests/test_eval_metrics.py` and `tests/test_report_md.py` (synthetic).
- **Prompt-tuning rounds** (user decision 2026-11-09: every dev run is kept and compared).
  - A **round** = one prompt version run on dev. r0 = the 2026-10-29 baseline run.
  - Registry `src/llm/prompt_rounds/rounds.json`: per round, date, prompt hash per strategy, CARC
    job, GPU, what changed. A copy of that round's `system.txt`, `user.txt` and `fewshot.jsonl`
    lives in `src/llm/prompt_rounds/rN/` (synthetic, safe to read).
  - `tests/test_rounds.py` fails if the current prompts don't match the newest round, or if a
    snapshot doesn't reproduce its hashes. So **every prompt edit needs a new round entry**
    (next id, new hashes, one-line "changes", snapshot copy).
  - Predictions for all rounds live in the same append-only files; each line has its
    `prompt_hash`, and eval selects a round by hash (`read_predictions(path, prompt_hash)`).
  - `metrics --set dev [--round rN]` (default: the current prompts' round) →
    `reports/rounds/dev_rN/eval.json` + `errors_{config}.csv`. Refuses to overwrite an existing
    round without `--rescore` (use it only after a label revision, and log that in §3.6).
    eval.json also stores the round, its hashes, the ROW_IDs and a gold fingerprint.
    `--out DIR` (added 2026-12-01; also on `report_md`) writes the same files to DIR instead
    (dev: `eval.json`; test sets: `eval_{set}.json`). `--extra-pred-dir DIR` (repeatable, added
    2026-12-04) also reads prediction files from DIR; on test sets it requires `--out`, so extra
    configs never reach the shared `reports/eval_*.json`. Used for local-only runs →
    `reports/local/` (gitignored).
  - `src/eval/compare_rounds.py` → `reports/rounds_dev.md`: rounds table; per config × round
    TP/FP/FN/TN, sensitivity, PPV, specificity (Wilson), F1, grounded recall, verified quotes; Δ vs the
    previous round and F1 vs r0; exact McNemar per config for each step, Holm across configs
    within a step ("better" / "worse" only if Holm p < 0.05, else "comparable"). Refuses rounds
    scored on different notes or gold. Reads aggregates only.
  - The triage viewer has a round picker; pattern notes go to
    `data/triage/dev_{round}_patterns.jsonl` (round 0's 15 notes were renamed from
    `dev_patterns.jsonl`).
  - Workflow per round: edit prompts → add round + snapshot → tests → commit / push → CARC
    `git pull` + `sbatch ... dev` → fill `carc_job` → copy predictions back → `metrics --set dev`
    → `report_md --set dev` → hand-written summary → `compare_rounds`.
- **Triage viewer** (`src/eval/triage_app.py`, built 2026-11-09): `streamlit run
  src/eval/triage_app.py`. Localhost, **dev only** (hard-coded), never writes labels.
  - Lists every dev note with ≥1 wrong config (primary rule), most-missed first, with a filter by
    config. Shows the gold label, stratum, each config's answer / outcome / quote, and the note
    with the quotes highlighted.
  - A pattern box appends to `data/triage/dev_{round}_patterns.jsonl` (gitignored). Claude never
    reads it.
  - On dev: 24 error notes (21 gold no, 3 gold yes); 7 are wrong in ≥5 of 6 configs.
  - Tests: `tests/test_triage_app.py` (synthetic).

---

## 5. Status (2026-12-01, pilot complete: test sets scored incl. the r0 baseline, final report written)

**Labels (all in):**
- dev 30/30 (5 members; 8 yes, 22 no, 0 unclear after the 2026-11-06 and 2026-11-11
  revisions, §3.6).
- test_physician 50/50 (9 yes).
- test_physician_b 50/50, collected 2026-10-28. The yes rate was deliberately not inspected.
- test_a and test_b are frozen.

**CARC Discovery setup (done 2026-10-28):**
- Repo at `~/GOC-pilot` on Discovery (`dennisda`), cloned via a **read-only deploy key**
  (`~/.ssh/id_ed25519_goc`, `Host github.com` entry in `~/.ssh/config`).
  - Code flows PC → GitHub → `git pull` on CARC. Never push from CARC.
- 4 parquets copied (sha256 verified): candidates, dev_sample, test_sample (= test_a),
  test_b_sample. Repo and `data/` are `chmod 700`.
- `carc_setup.sh` done: Python 3.11.9 `.venv`, Ollama 0.40.12 in `~/.local/ollama-0.40.12`,
  models in `/scratch1/dennisda/ollama-models`. All 3 IDs match `slurm/models.txt`.
- Account `xiangren_1987`. The `gpu` partition offers a100, a40, l40s, p100 and v100; we use
  **a100** only.

**Dev run (CARC job 13535035, A100, 2026-10-29):**
- 5 configs ok 30/30. gemma3:4b zero-shot ok 29/30, with 1 `truncated` (ROW_ID 472101: output
  hit `num_predict`, not context).
- Predictions are in `data/predictions/` on the PC (30 lines each).
- Prompt hashes: zero-shot `6a3991073695`, few-shot `c13e3a72a57a`.

**Dev results, round r0 (run 2026-10-29, re-scored 2026-11-11 on revised labels).** Full tables
are in [`reports/rounds/dev_r0/results.md`](reports/rounds/dev_r0/results.md); all rounds side by
side in [`reports/rounds_dev.md`](reports/rounds_dev.md).
- Best by F1: llama3.1 few-shot (sens 0.75, PPV 0.60, spec 0.82, F1 0.67) and qwen3 few-shot
  (sens 1.00, PPV 0.47, F1 0.64). The 8b configs are statistically indistinguishable (Holm p
  0.77–1.0).
- gemma3:4b says yes to almost everything (spec 0.00–0.05). McNemar puts it below every 8b config
  (Holm p 0.004–0.031).
- The main error is **false positives**, not misses, almost all in `cues_present` notes.
- Dev has only 8 positives, so prompt tuning will be noisy.

**Dev error triage (round 1, done 2026-11-09).**
- Triage viewer: the user found most FPs are notes with a **CMO status / order line** or a
  **planned meeting alongside a family update** (status / logistics, no goals discussed).
- Synthetic notes `syn_001`–`syn_005` in `tests/fixtures/synthetic_notes.jsonl` (drafted by
  Claude from the user's description, checked by the user): CMO status (no) + contrast (yes),
  planned meeting + update (no) + contrast (yes), family update without goals (no). They are
  held-out checks, not few-shot examples.
- Prompt changes (user-approved 2026-11-09):
  - `system.txt`: CMO / comfort orders join the code-status rule. The planned-meeting rule now
    covers "family updated today" and adds that a real conversation plus a planned follow-up is
    still yes. A new test: before yes, find the sentence describing the conversation itself
    (who, and what goals / values / prognosis / preferences). `evidence_span` must be that
    sentence; a status, order, consult, plan or update means null and no.
  - `fewshot.jsonl`: 4th example `syn_d_cmo_update_no` (hard no).
  - New prompt hashes: zero-shot `84e5a005cefb`, few-shot `eea596c7e013`. Registered as round
    **r1** (`src/llm/prompt_rounds/r1/`).
- **gemma3:4b stays** in all runs and results (user decision 2026-11-09).

**Dev results, round r1 (CARC job 13933520, A100, scored 2026-11-11 on revised labels).** All
180 calls ok. Details and hand-written summary in
[`reports/rounds/dev_r1/results.md`](reports/rounds/dev_r1/results.md).
- No config changed significantly from r0 (McNemar, all Holm p = 1.0).
- llama3.1: −3 FP and no new misses in both strategies. Few-shot F1 0.67 → 0.80 (sens 0.75,
  PPV 0.86, spec 0.95); zero-shot 0.61 → 0.70. Its verified quotes dropped (zero-shot 7/12 on
  yes; strict F1 few-shot 0.62, zero-shot 0.53).
- qwen3: few-shot −1 FP (F1 0.64 → 0.67, 8 FP left); zero-shot unchanged (12 FP, F1 0.57).
- The 8b configs are still tied (Holm p ≥ 0.16). gemma3:4b says yes to all 30 notes.
- FPs still almost all in `cues_present`.
- Predictions: the CARC files hold both rounds (r0 lines, then r1 lines; eval picks by hash).
  A spare copy of the run-1 download is in `data/prediction_runs/run1/`.

**Round r2 prompts (registered 2026-11-11).** The user wrote both prompts after the r1 triage.
- `system.txt` is a two-test definition:
  - (A) a conversation with the patient / family / HCP already took place, or they made an
    overall-direction decision;
  - (B) the conversation has content.
- It also lists 9 always-no patterns and 3 yes patterns, plus a 4-step procedure, and requires
  that `evidence_span` passes both A and B.
- `fewshot.jsonl` has 16 synthetic examples (6 yes, 10 no), confirmed fully synthetic by the
  user.
- Hashes: zero-shot `98dca2eeac05`, few-shot `70187780106a`. `num_ctx` is now 16384 (§4.4).

**Dev results, round r2 (CARC job 14030227, A100, scored 2026-11-17).** 179/180 calls ok
(gemma3 few-shot `truncated` on ROW_ID 561002, gold no). Details and hand-written summary in
[`reports/rounds/dev_r2/results.md`](reports/rounds/dev_r2/results.md).
- Only gemma3 few-shot changed significantly from r1: −12 FP, +1 FN (Holm p = 0.021).
- llama3.1 zero-shot leads on point estimates: F1 0.84 (sens 1.00, PPV 0.73, spec 0.86).
  llama3.1 few-shot fell back to 0.67 (+3 FP). qwen3 few-shot 0.67, zero-shot 0.59.
- The 8b configs are still tied (Holm p ≥ 0.078). Every 8b config has recall ≥ 0.75.
- On this Mac, `../GOC-labeler` had to be pulled to get the 2026-11-11 label revision; r2 was
  first scored on the stale labels, then re-scored with `--rescore` (no label changed).
- Predictions: `data/predictions/` now holds r0, r1 and r2 lines (copy of
  `data/prediction_runs/run2/`); the previous r0-only local files are in
  `data/predictions_backup_r0only/`.

**Round r3 (registered 2026-11-19).** In r2, llama3.1 zero-shot rose (F1 0.84) but llama3.1
few-shot fell back (0.80 → 0.67), so the user asked to test the r2 system prompt with the 4 r1
few-shot examples instead of the 16 r2 examples.
- `system.txt` and `user.txt` are unchanged from r2. `fewshot.jsonl` = the r1 file (2 yes, 2 no).
  Its outputs are consistent with the r2 rules.
- Hashes: zero-shot `98dca2eeac05` (**same as r2**), few-shot `152a46a1e633`.
- Zero-shot is not rerun (user decision 2026-11-19). `run.py` resume skips it because predictions
  with that hash already exist, so r3 zero-shot = r2 zero-shot, and r2's record stays untouched.
  In `rounds_dev.md`, zero-shot r2 → r3 shows no change by construction.
- `tests/test_llm_prompts.py` now expects 4 examples (2 yes, 2 no).

**Dev results, round r3 (CARC job 14366175, A100, scored 2026-11-19).** Few-shot 89/90 calls ok
(gemma3 `truncated` on ROW_ID 561002 again, gold no); zero-shot skipped as planned. Details and
hand-written summary in [`reports/rounds/dev_r3/results.md`](reports/rounds/dev_r3/results.md).
- No few-shot config changed significantly from r2 (Holm p ≥ 0.070).
- llama3.1 few-shot: −2 FP net (3 fixed, 1 new), F1 0.67 → 0.75 (sens 0.75, PPV 0.75,
  spec 0.91); still below r1 (0.80).
- qwen3 few-shot: identical answers on all 30 notes (F1 0.67).
- gemma3 few-shot: back to yes on almost everything (+10 FP, −1 FN, spec 0.55 → 0.09, Holm
  p = 0.070). The 16 r2 examples are what helped it.
- llama3.1 zero-shot still leads (F1 0.84, unchanged). The 8b configs are still tied (Holm
  p ≥ 0.062).
- Predictions: `data/predictions/` now holds the full CARC files (r0–r3; few-shot 120 lines,
  zero-shot 90), copied from `data/prediction_runs/run3/`. The downloaded raw replies there are
  only the flat first-round ones; the r1–r3 raw replies are still on CARC only (not used by
  eval).

**Reporting change (2026-11-19):** F1 strict is gone from all new reports, replaced by grounded
recall (§3.6, §4.5). `reports/rounds_dev.md` was regenerated; the r0–r3 results.md files were
left as they were.

**Round r4 (registered 2026-11-20; CARC job 14429508).** The r2 / r3
system / user prompt is unchanged (verified identical to the r3 snapshot), with
5 new physician-written synthetic few-shot examples instead of the 4 r1 ones.
- The examples are long, palliative-style notes (4 yes, 1 no), written by a physician (user
  confirmed 2026-11-28; earlier notes said "user-written"). The drafts are in
  `src/llm/fewshot_drafts/`, gitignored at the user's request (they are never pushed). They were
  converted to our format by a one-off script: sections joined into one note, metadata dropped.
  Every name, the pager number and the hospital / place names were replaced with MIMIC-style
  `[** **]` placeholders (user decision). The user approved the 4 evidence spans.
- Hashes: zero-shot `98dca2eeac05` (**same as r2 / r3**, not rerun), few-shot `8ebbfeef5e57`.
- `num_ctx` 16384 → 32768 (§4.4), so r4 changes two things at once (examples + context size).
- `tests/test_llm_prompts.py` now expects 5 examples (4 yes, 1 no).
- Committed and pushed (`9db1277`, `carc_job` in `5126783`); run on CARC as **job 14429508**
  (A100). Zero-shot was skipped by resume (its hash already had predictions); only the 3
  few-shot configs ran.

**Dev results, round r4 (CARC job 14429508, A100, scored 2026-11-23).** Few-shot 90/90 calls ok
(gemma3's `truncated` on ROW_ID 561002 did not recur at 32768); zero-shot skipped as planned.
Details and hand-written summary in [`reports/rounds/dev_r4/results.md`](reports/rounds/dev_r4/results.md).
- **llama3.1 few-shot answered `no`, with no quote, on all 30 notes** (0/8 positives; r3 6/8,
  F1 0.75 → NA). Checked on aggregates: no errors or cut-offs, prompts 10.4k–14.0k tokens
  (inside 32768), shorter replies (median latency 1.9 s → 1.3 s). qwen3 / gemma3 answered
  normally on the same prompts, and the last example is a `yes`. The cause is unknown; examples
  and `num_ctx` changed together, so they cannot be separated.
- qwen3 few-shot: 3 new misses, FP unchanged at 8 (1 fixed, 1 new): sens 1.00 → 0.62, F1
  0.67 → 0.48. gemma3 few-shot: still yes on 29/30 (F1 0.43).
- No r3 → r4 step is significant (all Holm p = 1.0). Even the llama3.1 collapse is 6 vs 2 notes
  (p = 0.29): with 8 positives, McNemar has little power on dev.
- llama3.1 zero-shot still leads (F1 0.84, unchanged since r2). It is formally tied with the
  qwen3 configs (Holm p = 0.086).
- Runtime: summed model latency per few-shot config was 1.1–2.7 min for 30 notes. The job's
  total elapsed time (`sacct -j 14429508`, includes model loading) was not recorded.
- Predictions: the full CARC files (r0–r4; few-shot 150 lines, zero-shot 90) are in
  `data/prediction_runs/run4/` and copied to `data/predictions/` on this Mac. The old local
  r0–r2 lines were checked to be an unchanged prefix of the new files. The r4 raw replies were
  not downloaded (the `raw/` copy holds r3's only); they are on CARC and not used by eval.

**Test config chosen and frozen (2026-11-23, §3.6).** llama3.1:8b zero-shot only, prompt
`98dca2eeac05`, `num_ctx` 16384. `src/llm/prompts/FROZEN` holds only the zero-shot hash. No
`--pair`s (single config).

**Test results, llama3.1 zero-shot (CARC, A100, scored 2026-11-26, commit `bdace5a`).**
Predictions in `data/prediction_runs/test/` and `data/predictions/`. test_a 50/50 ok; test_b
49/50 ok, 1 `truncated` (ROW_ID 473790, output hit `num_predict`, gold no, scored as no). No
gold `unclear`. Reports: `reports/results_{test_a,test_b,combined}.md`.

| Set | gold yes | TP / FP / FN / TN | sens | PPV | spec | F1 |
|---|---|---|---|---|---|---|
| test_a | 9/50 | 8 / 11 / 1 / 30 | 0.89 (0.57–0.98) | 0.42 (0.23–0.64) | 0.73 (0.58–0.84) | 0.57 |
| test_b | 11/50 | 11 / 26 / 0 / 13 | 1.00 (0.74–1.00) | 0.30 (0.17–0.46) | 0.33 (0.21–0.49) | 0.46 |
| combined | 20/100 | 19 / 37 / 1 / 43 | 0.95 (0.76–0.99) | 0.34 (0.23–0.47) | 0.54 (0.43–0.64) | 0.50 |

- Misses are rare; false positives dominate, worst on the cue-rich, near-death test_b. All 11
  test_a FPs are in cues_present (cues_missing 15/15 TN, 0 positives).
- Verified quotes on yes: 42/56. Grounded recall (combined) 0.60 (0.39–0.78).
- Well below dev (F1 0.84), consistent with dev being tuned on and revised after seeing output.

**Test results, llama3.1 few-shot r3 (CARC jobs 14943319 / 14943320, A100, scored
2026-11-28).** Both 50/50 ok, hash `152a46a1e633`, 0 errors. Median latency 3.3 s (test_a) /
4.0 s (test_b); max prompt 7.7k tokens. Scored with the pre-named pair; the zero-shot rows were
checked identical to `bdace5a`. Hand-written summaries are in each `reports/results_*.md`.

| Set | TP / FP / FN / TN | sens | PPV | spec | F1 | McNemar zero vs few (only-zero / only-few right) |
|---|---|---|---|---|---|---|
| test_a | 8 / 11 / 1 / 30 | 0.89 (0.57–0.98) | 0.42 (0.23–0.64) | 0.73 (0.58–0.84) | 0.57 | 4 / 4, p = 1.00 |
| test_b | 9 / 29 / 2 / 10 | 0.82 (0.52–0.95) | 0.24 (0.13–0.39) | 0.26 (0.15–0.41) | 0.37 | 8 / 3, p = 0.23 |
| combined | 17 / 40 / 3 / 40 | 0.85 (0.64–0.95) | 0.30 (0.20–0.43) | 0.50 (0.39–0.61) | 0.44 | 12 / 7, p = 0.36 |

- **Comparable** on every set (no p < 0.05). Point estimates favor zero-shot, entirely from
  test_b; on test_a the totals are identical (but 8 notes differ, 4 each way).
- Few-shot grounded recall is higher: combined 0.65 (0.43–0.82) vs 0.60; quotes verified on yes
  43/57.
- Both configs over-call yes (56–57 yes calls for 20 gold positives, PPV ≈ 0.3). This is the
  main error.

**Few-shot (r3) test run steps (§3.6, 2026-11-26), all done:**
1. ✅ r3 re-freeze pushed (`de581d2`, which also cut the slurm time limit to 30 min) and pulled
   on CARC.
2. ✅ Submitted on CARC 2026-11-26 (A100): **test_a job 14943319**, **test_b job 14943320**
   (`slurm/run_llm.sbatch test_X llama3.1:8b few_shot`).
3. ✅ Copy `llama3.1-8b_few_shot_test_a.jsonl` and `..._test_b.jsonl` into
   `data/prediction_runs/test/`, then into `data/predictions/`. Check 50/50 with hash
   `152a46a1e633`.
   Before copying, check the CARC logs (`slurm/logs/goc-llm-<job>.out`): `ok 50` and any error
   types / ROW_IDs. Also check: ROW_IDs match the sample, no other prompt hash, error ROW_IDs
   (counts and IDs only).
4. ✅ `python -m src.eval.metrics --set SET --pair llama3.1-8b_zero_shot llama3.1-8b_few_shot` for
   test_a, test_b and combined → `report_md --set SET`. The zero-shot rows must match `bdace5a`.
   Failed predictions count as `no` (§4.5), as for zero-shot.
5. ✅ Write a hand-written summary (between `<!-- summary:start -->` / `<!-- summary:end -->`) in
   each `reports/results_{test_a,test_b,combined}.md`: zero-shot vs few-shot, the McNemar
   result (call them "comparable" unless p < 0.05), and the caveats (few-shot added after the
   zero-shot test results were seen; zero-shot stays primary; test_b PPV not comparable with
   test_a).
6. ✅ Add the few-shot test results table under the zero-shot one in this section.

**Final report (2026-11-28):** [`reports/final_report.md`](reports/final_report.md) (`59e6d5e`,
later edits `0f7a1c8`, `a6f0742`; r0 baseline added in `445351b`).

**Test results, r0 baseline (llama3.1, untuned r0 prompts; CARC A100, scored 2026-12-01,
`445351b`).** Code and `FROZEN["baseline_r0"]` in `1f5b38e`. All 4 files 50/50 with hash
`6a3991073695` (zero-shot) / `c13e3a72a57a` (few-shot), ROW_IDs match the samples, 0 errors;
max prompt 6.8k tokens (`num_ctx` 16384). Files `llama3.1-8b_{zero_shot,few_shot}_r0_{set}.jsonl`
in `data/prediction_runs/test/` and `data/predictions/`. Scored with the existing pair only (no r0
pair); every zero-shot / few-shot value in `eval_*.json` was checked unchanged. Descriptive only.

| Set | Config | TP / FP / FN / TN | sens | PPV | spec | F1 | grounded recall |
|---|---|---|---|---|---|---|---|
| test_a | zero-shot r0 | 9 / 15 / 0 / 26 | 1.00 (0.70–1.00) | 0.38 (0.21–0.57) | 0.63 (0.48–0.76) | 0.55 | 0.78 |
| test_a | few-shot r0 | 7 / 13 / 2 / 28 | 0.78 (0.45–0.94) | 0.35 (0.18–0.57) | 0.68 (0.53–0.80) | 0.48 | 0.44 |
| test_b | zero-shot r0 | 10 / 31 / 1 / 8 | 0.91 (0.62–0.98) | 0.24 (0.14–0.39) | 0.21 (0.11–0.36) | 0.38 | 0.73 |
| test_b | few-shot r0 | 10 / 27 / 1 / 12 | 0.91 (0.62–0.98) | 0.27 (0.15–0.43) | 0.31 (0.19–0.46) | 0.42 | 0.55 |
| combined | zero-shot r0 | 19 / 46 / 1 / 34 | 0.95 (0.76–0.99) | 0.29 (0.20–0.41) | 0.42 (0.32–0.53) | 0.45 | 0.75 |
| combined | few-shot r0 | 17 / 40 / 3 / 40 | 0.85 (0.64–0.95) | 0.30 (0.20–0.43) | 0.50 (0.39–0.61) | 0.44 | 0.50 |

- Zero-shot r0 → r2 (combined): −9 FP, same 19 TP; F1 0.45 → 0.50 (dev 0.61 → 0.84).
- Few-shot r0 → r3: identical combined totals from different notes (r3 better on test_a, r0 on
  test_b).
- Zero-shot r0 has higher grounded recall than r2 (0.75 vs 0.60); few-shot r0 has 1 quote given
  with a `no`. Few-shot r0 is the only config with a `cues_missing` FP (test_a, 1).
- Prompt tuning gave at most a small gain on test; over-calling `yes` was there before tuning.
- Hand-written summaries in each `reports/results_*.md` and `final_report.md` §5.3 / §6 updated
  (no post-hoc caveat, user decision; see §3.6). CARC job IDs not recorded.

**Local-only work** (not committed, user decision 2026-12-04) is documented in the
gitignored `CLAUDE.local.md`; its results live in the gitignored `reports/local/`.

**Pilot complete.** Silver labeling (Stage 6) was dropped (§3.6, 2026-11-28). Possible future
work, not started: larger local models, a fresh and larger test set, a two-step prompt (see the
report's §8).

**Future work: reducing false positives (suggestions, 2026-12-04; not started).** Over-calling
`yes` is the main test error (PPV ≈ 0.3). The model mistakes notes that *mention* GOC-related
things (comfort-care orders, code status, planned meetings, updates) for notes that document a
conversation. Ideas, in the order of expected value:

- **Precondition: new labeled data.** Any fix needs a new, larger dev set and a fresh test set.
  - Dev (30 notes, 8 positives) is too small to measure a false-positive fix, and a strong
    model can already be near-perfect on it.
  - test_a / test_b have been reused for several comparisons after their first scoring. Do not
    tune on their errors or read their false-positive notes, or every later test number is
    optimistic.
  - Enrich the new set for cue-rich notes charted near death, stratify it by note type, and aim
    for 10–15 positives per type you care about (more discharge summaries and Social Work notes).
1. **Second-pass check on `yes` answers** (the two-step prompt). Only `yes` calls get a second
   prompt with the quoted sentence and narrow questions:
   - Did the conversation actually happen (not planned)?
   - Were the patient, family or proxy part of it?
   - Was it about goals, values, prognosis or preferences, rather than a status, order or update?

   A fixed rule turns the answers into yes / no. It can only remove `yes` calls, so recall drops
   at most a little.
2. **Examples aimed at the failure modes.**
   - Discharge-summary hard negatives (a hospital-course summary that mentions CMO or hospice
     without describing a conversation).
   - Social Work positives: the few-shot misses are mostly Social Work notes (8B few-shot misses
     2 of 6 Social Work positives; zero-shot 0).
   - The physician-written r4 examples need `num_ctx` 32768.
3. **A score instead of a bare yes / no.** Read P(yes) from token log-probabilities and choose
   the cut-off for the wanted sensitivity / PPV on dev. vLLM provides them; check whether the
   Ollama version in use does.
4. **Reasoning before the answer.** Add a short reasoning field ahead of `evidence_span` in the
   output schema. Needs a higher `num_predict` and is slower.
5. **Clarify the discharge-summary rule with the physician.** Most configs call `yes` on most
   gold-no discharge summaries (combined: 8B few-shot 7/7, r0 zero-shot 7/7, r0 few-shot 6/7,
   8B zero-shot 3/7). The definition may be unclear for summaries of earlier conversations (the
   edge-case table counts secondhand reports as `yes`). Have a second labeler label part of the
   new set, to see whether humans agree on these notes.

Not recommended:
- **Rotating cross-validation by note type** (test on Physician notes, then discharge summaries,
  then the rest) on the current data.
  - With fixed prompts nothing is fitted, so it only repeats the per-type breakdown.
  - The folds are tiny: Discharge summary 10 notes (3 positive), General 12 (3), Social Work
    9 (6).
  - Tuning on test_a / test_b would leave no held-out set.
  - Instead: report per note type; tune any type-specific choice on the new dev set (or stratified
    k-fold over pooled dev notes); confirm once on the fresh test set. Leave-one-type-out
    (does tuning on one type carry over to another?) only once each type has dozens of labeled
    notes.
- **Flipping a `yes` without a verified quote to `no`.** Grounded recall is about 0.60, so it would
  cut sensitivity from 0.95 to about 0.60 for the primary config.

**Notes:**
- **Earlier local runs (superseded).** Local dev runs stopped partway when the PC hard-powered-off
  (Kernel-Power 41, no bugcheck; 4 earlier occurrences since June, so likely PSU / stability, not
  the code).
  - Partial local predictions: llama3.1 zero-shot 6/30, few-shot 14/30, others 3-note smoke runs
    only. They are in `data/predictions_local_partial/` and not used in eval.
  - In the smoke runs only 9/15 quotes were verified, and models often gave a quote with `no`.

---

## 6. Reference

### Glossary
- **GOC**: goals of care. See the operational definition in §3.3.
- **Cue / cue family**: a screening phrase / a group of related phrases (§4.2). Used only for
  sampling.
- **Stratum**: the sampling group of a note (cues_present, cues_missing, strong). Not a label.
- **test_a / test_b / combined**: the original test set / the enriched supplement / both
  together.
- **Config**: model + prompting strategy (zero_shot or few_shot).
- **Evidence span**: the verbatim quote a model gives for its answer. It is "verified" if it
  appears exactly in the note.
- **Primary / exclude_unclear**: scoring variants (§4.5).
- **Grounded recall**: share of gold-yes notes the model called yes with a verified quote (§4.5).
  It replaced the old "strict" variant / F1 strict.
- **Sensitivity** (= recall): share of true GOC notes the model finds. **PPV**: share of the model's yes
  calls that are right. **Specificity**: share of non-GOC notes the model correctly calls no.
  **F1**: harmonic mean of sensitivity and PPV.
- **Wilson CI**: 95% confidence interval for a proportion, well-behaved at small n.
- **McNemar / Holm**: paired test of two models on the same notes / correction for testing many
  pairs.
- **Silver labels**: LLM-generated labels on the unlabeled pool (weak supervision). Planned as
  Stage 6, dropped from the pilot 2026-11-28.

### Repo layout
```
data/                 # GITIGNORED — never read by Claude
  raw/<table>/        # MIMIC CSVs: noteevents, admissions, patients, diagnoses_icd
  parquet/            # one-time Parquet conversion, queried directly by DuckDB
  derived/            # cohort, candidates, strata, test/dev samples
  assignments/        # ID-only labeling assignments
  labels/             # returned label files
  predictions/        # model outputs
src/
  ingest/             # csv → parquet, profile
  cohort/             # cohort + candidate notes
  sampling/           # cues, strata, draw   ← never imported by eval
  labeling/           # Streamlit app, schema, assign, collect, export_kit
  llm/                # schema, prompts/, fewshot.jsonl (synthetic), notes, run, validate
  eval/               # metrics.py (CIs, McNemar, span rates, error ROW_IDs), report_md.py,
                      # triage_app.py (local dev error viewer)
  weak/               # empty: silver labeling dropped from the pilot (2026-11-28)
tests/                # synthetic data only; fixtures/ for synthetic notes
docs/labeling.md      # labeler guide (also the GOC-labeler README)
docs/carc.md          # running the LLM pipeline on USC CARC Discovery
reports/              # aggregate results only
.streamlit/           # local-only app config
```
See `ARCHITECTURE.md` for the pipeline diagram, module contracts and repos.

### Environment
- Python 3.12 in the PyCharm `.venv` (user approved 3.12 over 3.11). `uv` isn't installed;
  install with `.venv/Scripts/python.exe -m pip`.
- Run modules from the repo root as `python -m src.<module>.<file>`. Tests:
  `python -m pytest tests`.
- Installed: `duckdb`, `pandas`, `pyarrow`, `pydantic`, `scikit-learn`, `statsmodels`,
  `streamlit`, `pytest`, `nbstripout`.
- Inference: `ollama` (vLLM needs WSL on Windows).
- Git: github.com/dennisdang5/GOC-pilot is **private** (see §1).

### MIMIC-III gotchas
- Column names are UPPERCASE in the CSVs.
- `NOTEEVENTS.TEXT` contains embedded newlines. Convert with proper CSV quoting, and verify the
  row count is 2,083,180.
- DuckDB queries Parquet files directly (`FROM 'data/parquet/noteevents.parquet'`). There's no
  database server and no `.duckdb` file.
- Category strings vary in case and whitespace. Profile first, then paste exact literals.
- ICD-9 codes have no decimal: V66.7 → `'V667'`.
- Dates are shifted per patient. Intervals are valid; absolute dates are meaningless.
- Filter `COALESCE(ISERROR, 0) = 0`.
- Neonates are included. Age >89 appears as ~300 years; treat >200 as 90+.
