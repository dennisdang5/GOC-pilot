# Results: combined set

<!-- summary:start -->
## Summary

*Hand-written, 2026-11-28; r0 baseline added 2026-12-01. Re-renders keep this block
as-is, so check it against the tables after any re-score.*

**Finding.** On the 100 combined notes, **zero-shot and few-shot are comparable**: of the 19
notes where they disagree, zero-shot is right on 12 and few-shot on 7 (McNemar p = 0.36). Point
estimates favor zero-shot (F1 0.50 vs 0.44; sensitivity 0.95 vs 0.85; PPV 0.34 vs 0.30;
specificity 0.54 vs 0.50). The whole gap comes from test_b; on test_a the totals are identical.

- Both configs find most GOC notes but **over-call `yes`**: 56 (zero-shot) and 57 (few-shot)
  `yes` calls for 20 gold positives. PPV ≈ 0.3 means about 2 of every 3 `yes` calls are wrong.
- Both are far below their dev scores (zero-shot dev F1 0.84; few-shot r3 dev F1 0.75).
  Dev was tuned on and its labels revised after seeing output, so dev was optimistic.
- Grounded recall: zero-shot 0.60, few-shot 0.65. Quotes verified on `yes`: 42/56 vs 43/57.
- Failed calls: zero-shot 1 (`truncated`, gold no, scored as `no`), few-shot 0.
- Run cost: few-shot median latency 3.3 s (test_a) / 4.0 s (test_b) per note; max prompt 7.7k
  tokens, inside `num_ctx` 16384.

**r0 baseline (untuned prompts).** The dev round-0 prompts, written before any tuning
(zero-shot `6a3991073695`; few-shot `c13e3a72a57a`, 3 synthetic examples), were run on the same
notes with the same settings (`num_ctx` 16384). They are shown side by side only: no McNemar
test is run against r0.
- Zero-shot r0 → r2: r2 makes 9 fewer FPs (37 vs 46) and finds the same 19 positives.
  Specificity 0.42 → 0.54, PPV 0.29 → 0.34, F1 0.45 → 0.50. The confidence intervals overlap.
- Few-shot r0 → r3: **identical combined totals** (17 / 40 / 3 / 40, F1 0.44), but from
  different notes. r3 is better on test_a (F1 0.57 vs 0.48) and r0 is better on test_b
  (0.42 vs 0.37).
- Over-calling was already there before tuning: 65 (zero-shot r0) and 57 (few-shot r0) `yes`
  calls for 20 gold positives.
- Grounded recall is higher for zero-shot r0 than for r2 (0.75 vs 0.60; verified quotes on `yes`
  55/65). This matches dev, where verified quotes fell after r1 required the quote to be the
  sentence that describes the conversation. Few-shot: r0 0.50 vs r3 0.65.
- Overall, prompt tuning gave at most a small gain on test, and it did not fix the main error
  (over-calling `yes`). On dev, zero-shot F1 rose from 0.61 (r0) to 0.84 (r2); on test it rose
  from 0.45 to 0.50.

**Caveats.**
- llama3.1 **zero-shot is the selected (primary) config**, frozen on dev on 2026-11-23. Few-shot
  (r3 prompts, `152a46a1e633`) was added on 2026-11-26, **after the zero-shot test results had
  been seen** (CLAUDE.md §3.6). It is a secondary comparison and is not used to re-select the
  config.
- Both configs share the same system / user prompt (`98dca2eeac05`); few-shot adds the 4 synthetic
  r3 examples (2 yes, 2 no). So any difference comes from the examples.
- The McNemar pair was named before the few-shot run. One test set, one physician labeler, no
  adjudication. test_b is enriched for positives, so its PPV is not comparable with test_a's.
<!-- summary:end -->

## Sample

- Notes: **100**. Gold labels: yes 20 · no 80.
- `cues_missing`: yes 0 · no 15.
- `cues_present`: yes 9 · no 26.
- `strong`: yes 11 · no 39.
- The sample is deliberately enriched for GOC, so these rates do **not** describe MIMIC-III as a whole.

## Main results (primary rule)

Failed model calls count as `no`. Proportions show the estimate and its 95% Wilson CI. Rows are sorted by F1.

| config | TP / FP / FN / TN | sensitivity (recall) | PPV (precision) | specificity | F1 | failures |
|---|---|---|---|---|---|---|
| `llama3.1-8b_zero_shot` | 19 / 37 / 1 / 43 | 0.95 (0.76-0.99) | 0.34 (0.23-0.47) | 0.54 (0.43-0.64) | 0.50 | 1 |
| `llama3.1-8b_zero_shot_r0` | 19 / 46 / 1 / 34 | 0.95 (0.76-0.99) | 0.29 (0.20-0.41) | 0.42 (0.32-0.53) | 0.45 | 0 |
| `llama3.1-8b_few_shot_r0` | 17 / 40 / 3 / 40 | 0.85 (0.64-0.95) | 0.30 (0.20-0.43) | 0.50 (0.39-0.61) | 0.44 | 0 |
| `llama3.1-8b_few_shot` | 17 / 40 / 3 / 40 | 0.85 (0.64-0.95) | 0.30 (0.20-0.43) | 0.50 (0.39-0.61) | 0.44 | 0 |

Failures by type: `llama3.1-8b_zero_shot` truncated 1.

## By stratum (primary rule)

`*` = fewer than 5 gold positives in that group, so its sensitivity is barely informative.

| config | group | TP / FP / FN / TN | sensitivity (recall) | PPV (precision) | specificity |
|---|---|---|---|---|---|
| `llama3.1-8b_zero_shot` | `cues_missing` * | 0 / 0 / 0 / 15 | NA | NA | 1.00 (0.80-1.00) |
| `llama3.1-8b_zero_shot` | `cues_present` | 8 / 11 / 1 / 15 | 0.89 (0.57-0.98) | 0.42 (0.23-0.64) | 0.58 (0.39-0.74) |
| `llama3.1-8b_zero_shot` | `strong` | 11 / 26 / 0 / 13 | 1.00 (0.74-1.00) | 0.30 (0.17-0.46) | 0.33 (0.21-0.49) |
| `llama3.1-8b_zero_shot_r0` | `cues_missing` * | 0 / 0 / 0 / 15 | NA | NA | 1.00 (0.80-1.00) |
| `llama3.1-8b_zero_shot_r0` | `cues_present` | 9 / 15 / 0 / 11 | 1.00 (0.70-1.00) | 0.38 (0.21-0.57) | 0.42 (0.26-0.61) |
| `llama3.1-8b_zero_shot_r0` | `strong` | 10 / 31 / 1 / 8 | 0.91 (0.62-0.98) | 0.24 (0.14-0.39) | 0.21 (0.11-0.36) |
| `llama3.1-8b_few_shot_r0` | `cues_missing` * | 0 / 1 / 0 / 14 | NA | 0.00 (0.00-0.79) | 0.93 (0.70-0.99) |
| `llama3.1-8b_few_shot_r0` | `cues_present` | 7 / 12 / 2 / 14 | 0.78 (0.45-0.94) | 0.37 (0.19-0.59) | 0.54 (0.35-0.71) |
| `llama3.1-8b_few_shot_r0` | `strong` | 10 / 27 / 1 / 12 | 0.91 (0.62-0.98) | 0.27 (0.15-0.43) | 0.31 (0.19-0.46) |
| `llama3.1-8b_few_shot` | `cues_missing` * | 0 / 0 / 0 / 15 | NA | NA | 1.00 (0.80-1.00) |
| `llama3.1-8b_few_shot` | `cues_present` | 8 / 11 / 1 / 15 | 0.89 (0.57-0.98) | 0.42 (0.23-0.64) | 0.58 (0.39-0.74) |
| `llama3.1-8b_few_shot` | `strong` | 9 / 29 / 2 / 10 | 0.82 (0.52-0.95) | 0.24 (0.13-0.39) | 0.26 (0.15-0.41) |

## By part (primary rule)

`*` = fewer than 5 gold positives in that group, so its sensitivity is barely informative.

| config | group | TP / FP / FN / TN | sensitivity (recall) | PPV (precision) | specificity |
|---|---|---|---|---|---|
| `llama3.1-8b_zero_shot` | `test_a` | 8 / 11 / 1 / 30 | 0.89 (0.57-0.98) | 0.42 (0.23-0.64) | 0.73 (0.58-0.84) |
| `llama3.1-8b_zero_shot` | `test_b` | 11 / 26 / 0 / 13 | 1.00 (0.74-1.00) | 0.30 (0.17-0.46) | 0.33 (0.21-0.49) |
| `llama3.1-8b_zero_shot_r0` | `test_a` | 9 / 15 / 0 / 26 | 1.00 (0.70-1.00) | 0.38 (0.21-0.57) | 0.63 (0.48-0.76) |
| `llama3.1-8b_zero_shot_r0` | `test_b` | 10 / 31 / 1 / 8 | 0.91 (0.62-0.98) | 0.24 (0.14-0.39) | 0.21 (0.11-0.36) |
| `llama3.1-8b_few_shot_r0` | `test_a` | 7 / 13 / 2 / 28 | 0.78 (0.45-0.94) | 0.35 (0.18-0.57) | 0.68 (0.53-0.80) |
| `llama3.1-8b_few_shot_r0` | `test_b` | 10 / 27 / 1 / 12 | 0.91 (0.62-0.98) | 0.27 (0.15-0.43) | 0.31 (0.19-0.46) |
| `llama3.1-8b_few_shot` | `test_a` | 8 / 11 / 1 / 30 | 0.89 (0.57-0.98) | 0.42 (0.23-0.64) | 0.73 (0.58-0.84) |
| `llama3.1-8b_few_shot` | `test_b` | 9 / 29 / 2 / 10 | 0.82 (0.52-0.95) | 0.24 (0.13-0.39) | 0.26 (0.15-0.41) |

## Evidence spans

Each quote the model gives is checked for an exact (whitespace-normalized, case-sensitive) match in the note. Shown as verified / given. **Grounded recall** is the share of gold-`yes` notes the model called `yes` with a verified quote (95% Wilson CI); a bad quote can only lower it.

| config | on `yes` answers | on `no` answers | grounded recall |
|---|---|---|---|
| `llama3.1-8b_zero_shot` | 42 / 56 | 0 / 0 | 0.60 (0.39-0.78) |
| `llama3.1-8b_zero_shot_r0` | 55 / 65 | 0 / 0 | 0.75 (0.53-0.89) |
| `llama3.1-8b_few_shot_r0` | 43 / 57 | 1 / 1 | 0.50 (0.30-0.70) |
| `llama3.1-8b_few_shot` | 43 / 57 | 0 / 0 | 0.65 (0.43-0.82) |

## Model comparisons (exact McNemar, Holm-adjusted; pre-named pairs)

Counts are notes that only A or only B got right. Pairs with Holm p ≥ 0.05 should be called comparable.

How the test works, in plain terms:

- It ignores notes that both models got right or both got wrong, and looks only at the notes where they disagree.
- If one model wins most of those notes, it is probably really better. If the split is close to even, the difference could just be luck.
- **p** is the chance of a split at least this lopsided if the two models were really equally good. Below 0.05 counts as a real difference.
- **Holm p** raises the bar, because we compare many pairs. The more tests you run, the more likely one passes by luck.

| A | B | only A right | only B right | p | Holm p |  |
|---|---|---|---|---|---|---|
| `llama3.1-8b_zero_shot` | `llama3.1-8b_few_shot` | 12 | 7 | 0.359 | 0.359 | comparable |

## How to read this

- **Sensitivity** (= recall): share of gold-`yes` notes the model called `yes`.
- **PPV** (precision): share of the model's `yes` calls that are gold `yes`.
- **Specificity**: share of gold-`no` notes the model called `no`.
- **F1**: harmonic mean of sensitivity and PPV (point estimate only).
- **Wilson CI**: a 95% interval for a proportion that behaves well with small counts.
- **McNemar**: tests whether two models differ on the same notes. Holm adjusts for testing many pairs.
- Accuracy is not reported. With mostly-`no` gold labels, a model that always says `no` would look accurate while finding nothing.
- Small sample: 100 notes, 20 gold positives. Intervals are wide and single-note changes move the point estimates a lot.
