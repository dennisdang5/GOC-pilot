# Results: test_b set

<!-- summary:start -->
## Summary

*Hand-written, 2026-11-28; r0 baseline added 2026-12-01. Re-renders keep this block
as-is, so check it against the tables after any re-score.*

**Finding.** On test_b, few-shot does worse on point estimates in every metric: +3 FP and +2 FN
(sensitivity 1.00 → 0.82, PPV 0.30 → 0.24, specificity 0.33 → 0.26, F1 0.46 → 0.37). The
difference is **not significant**: of the 11 notes where they disagree, zero-shot is right on 8
and few-shot on 3 (McNemar p = 0.23, **comparable**).

- Both configs say `yes` to most notes (zero-shot 37/50, few-shot 38/50). test_b's non-GOC notes
  are cue-rich and charted near death (comfort orders, code status, planned meetings), the same
  patterns behind the dev false positives.
- Grounded recall is higher for few-shot (0.73 vs 0.55): its `yes` calls on gold-yes notes came
  with verified quotes more often. Quotes verified on `yes`: 29/38 vs 27/37.
- Zero-shot has 1 failed call (`truncated`, output hit `num_predict`; gold no), scored as `no`
  (user decision). Few-shot had none.

**r0 baseline (untuned prompts).** The dev round-0 prompts, written before any tuning
(zero-shot `6a3991073695`; few-shot `c13e3a72a57a`, 3 synthetic examples), were run on the same
notes with the same settings (`num_ctx` 16384). They are shown side by side only: no McNemar
test is run against r0.
- Zero-shot r0 → r2: r2 makes 5 fewer FPs (26 vs 31) and finds 1 more positive (11 vs 10).
  Specificity 0.21 → 0.33, F1 0.38 → 0.46.
- Few-shot r0 → r3: r3 is lower: 2 more FPs (29 vs 27) and 1 more miss (2 vs 1).
  F1 0.42 → 0.37.
- Grounded recall: zero-shot r0 0.73 vs r2 0.55; few-shot r0 0.55 vs r3 0.73. No failed calls
  in either r0 config.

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

- Notes: **50**. Gold labels: yes 11 · no 39.
- `strong`: yes 11 · no 39.
- The sample is deliberately enriched for GOC, so these rates do **not** describe MIMIC-III as a whole.

## Main results (primary rule)

Failed model calls count as `no`. Proportions show the estimate and its 95% Wilson CI. Rows are sorted by F1.

| config | TP / FP / FN / TN | sensitivity (recall) | PPV (precision) | specificity | F1 | failures |
|---|---|---|---|---|---|---|
| `llama3.1-8b_zero_shot` | 11 / 26 / 0 / 13 | 1.00 (0.74-1.00) | 0.30 (0.17-0.46) | 0.33 (0.21-0.49) | 0.46 | 1 |
| `llama3.1-8b_few_shot_r0` | 10 / 27 / 1 / 12 | 0.91 (0.62-0.98) | 0.27 (0.15-0.43) | 0.31 (0.19-0.46) | 0.42 | 0 |
| `llama3.1-8b_zero_shot_r0` | 10 / 31 / 1 / 8 | 0.91 (0.62-0.98) | 0.24 (0.14-0.39) | 0.21 (0.11-0.36) | 0.38 | 0 |
| `llama3.1-8b_few_shot` | 9 / 29 / 2 / 10 | 0.82 (0.52-0.95) | 0.24 (0.13-0.39) | 0.26 (0.15-0.41) | 0.37 | 0 |

Failures by type: `llama3.1-8b_zero_shot` truncated 1.

## By stratum (primary rule)

`*` = fewer than 5 gold positives in that group, so its sensitivity is barely informative.

| config | group | TP / FP / FN / TN | sensitivity (recall) | PPV (precision) | specificity |
|---|---|---|---|---|---|
| `llama3.1-8b_zero_shot` | `strong` | 11 / 26 / 0 / 13 | 1.00 (0.74-1.00) | 0.30 (0.17-0.46) | 0.33 (0.21-0.49) |
| `llama3.1-8b_few_shot_r0` | `strong` | 10 / 27 / 1 / 12 | 0.91 (0.62-0.98) | 0.27 (0.15-0.43) | 0.31 (0.19-0.46) |
| `llama3.1-8b_zero_shot_r0` | `strong` | 10 / 31 / 1 / 8 | 0.91 (0.62-0.98) | 0.24 (0.14-0.39) | 0.21 (0.11-0.36) |
| `llama3.1-8b_few_shot` | `strong` | 9 / 29 / 2 / 10 | 0.82 (0.52-0.95) | 0.24 (0.13-0.39) | 0.26 (0.15-0.41) |

## Evidence spans

Each quote the model gives is checked for an exact (whitespace-normalized, case-sensitive) match in the note. Shown as verified / given. **Grounded recall** is the share of gold-`yes` notes the model called `yes` with a verified quote (95% Wilson CI); a bad quote can only lower it.

| config | on `yes` answers | on `no` answers | grounded recall |
|---|---|---|---|
| `llama3.1-8b_zero_shot` | 27 / 37 | 0 / 0 | 0.55 (0.28-0.79) |
| `llama3.1-8b_few_shot_r0` | 28 / 37 | 0 / 0 | 0.55 (0.28-0.79) |
| `llama3.1-8b_zero_shot_r0` | 34 / 41 | 0 / 0 | 0.73 (0.43-0.90) |
| `llama3.1-8b_few_shot` | 29 / 38 | 0 / 0 | 0.73 (0.43-0.90) |

## Model comparisons (exact McNemar, Holm-adjusted; pre-named pairs)

Counts are notes that only A or only B got right. Pairs with Holm p ≥ 0.05 should be called comparable.

How the test works, in plain terms:

- It ignores notes that both models got right or both got wrong, and looks only at the notes where they disagree.
- If one model wins most of those notes, it is probably really better. If the split is close to even, the difference could just be luck.
- **p** is the chance of a split at least this lopsided if the two models were really equally good. Below 0.05 counts as a real difference.
- **Holm p** raises the bar, because we compare many pairs. The more tests you run, the more likely one passes by luck.

| A | B | only A right | only B right | p | Holm p |  |
|---|---|---|---|---|---|---|
| `llama3.1-8b_zero_shot` | `llama3.1-8b_few_shot` | 8 | 3 | 0.227 | 0.227 | comparable |

## How to read this

- **Sensitivity** (= recall): share of gold-`yes` notes the model called `yes`.
- **PPV** (precision): share of the model's `yes` calls that are gold `yes`.
- **Specificity**: share of gold-`no` notes the model called `no`.
- **F1**: harmonic mean of sensitivity and PPV (point estimate only).
- **Wilson CI**: a 95% interval for a proportion that behaves well with small counts.
- **McNemar**: tests whether two models differ on the same notes. Holm adjusts for testing many pairs.
- Accuracy is not reported. With mostly-`no` gold labels, a model that always says `no` would look accurate while finding nothing.
- Small sample: 50 notes, 11 gold positives. Intervals are wide and single-note changes move the point estimates a lot.
