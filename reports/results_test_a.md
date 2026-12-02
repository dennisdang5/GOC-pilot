# Results: test_a set

<!-- summary:start -->
## Summary

*Hand-written, 2026-11-28; r0 baseline added 2026-12-01. Re-renders keep this block
as-is, so check it against the tables after any re-score.*

**Finding.** On test_a, zero-shot and few-shot have **identical totals**: 8 / 11 / 1 / 30 TP /
FP / FN / TN, sensitivity 0.89, PPV 0.42, specificity 0.73, F1 0.57, and identical per-stratum
counts. They are not the same predictions: they disagree on 8 notes, 4 won by each (McNemar
p = 1.00, **comparable**). The examples moved individual answers without changing the totals.

- Both miss 1 of 9 gold positives. All 11 FPs per config are in `cues_present`; `cues_missing`
  is 15/15 correct `no` (no positives there).
- Quotes on `yes`: zero-shot 15/19 verified, few-shot 14/19. Grounded recall 0.67 vs 0.56.
- No failed calls in either config.

**r0 baseline (untuned prompts).** The dev round-0 prompts, written before any tuning
(zero-shot `6a3991073695`; few-shot `c13e3a72a57a`, 3 synthetic examples), were run on the same
notes with the same settings (`num_ctx` 16384). They are shown side by side only: no McNemar
test is run against r0.
- Zero-shot r0 → r2: r0 finds the 1 positive that r2 misses (sensitivity 1.00 vs 0.89) but
  makes 4 more FPs (15 vs 11). Specificity 0.63 → 0.73, F1 0.55 → 0.57.
- Few-shot r0 → r3: r3 makes 2 fewer FPs (11 vs 13) and finds 1 more positive (8 vs 7).
  F1 0.48 → 0.57. Few-shot r0 is the only config with an FP in `cues_missing` (1).
- Grounded recall: zero-shot r0 0.78 vs r2 0.67; few-shot r0 0.44 vs r3 0.56.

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

- Notes: **50**. Gold labels: yes 9 · no 41.
- `cues_missing`: yes 0 · no 15.
- `cues_present`: yes 9 · no 26.
- The sample is deliberately enriched for GOC, so these rates do **not** describe MIMIC-III as a whole.

## Main results (primary rule)

Failed model calls count as `no`. Proportions show the estimate and its 95% Wilson CI. Rows are sorted by F1.

| config | TP / FP / FN / TN | sensitivity (recall) | PPV (precision) | specificity | F1 | failures |
|---|---|---|---|---|---|---|
| `llama3.1-8b_few_shot` | 8 / 11 / 1 / 30 | 0.89 (0.57-0.98) | 0.42 (0.23-0.64) | 0.73 (0.58-0.84) | 0.57 | 0 |
| `llama3.1-8b_zero_shot` | 8 / 11 / 1 / 30 | 0.89 (0.57-0.98) | 0.42 (0.23-0.64) | 0.73 (0.58-0.84) | 0.57 | 0 |
| `llama3.1-8b_zero_shot_r0` | 9 / 15 / 0 / 26 | 1.00 (0.70-1.00) | 0.38 (0.21-0.57) | 0.63 (0.48-0.76) | 0.55 | 0 |
| `llama3.1-8b_few_shot_r0` | 7 / 13 / 2 / 28 | 0.78 (0.45-0.94) | 0.35 (0.18-0.57) | 0.68 (0.53-0.80) | 0.48 | 0 |

## By stratum (primary rule)

`*` = fewer than 5 gold positives in that group, so its sensitivity is barely informative.

| config | group | TP / FP / FN / TN | sensitivity (recall) | PPV (precision) | specificity |
|---|---|---|---|---|---|
| `llama3.1-8b_few_shot` | `cues_missing` * | 0 / 0 / 0 / 15 | NA | NA | 1.00 (0.80-1.00) |
| `llama3.1-8b_few_shot` | `cues_present` | 8 / 11 / 1 / 15 | 0.89 (0.57-0.98) | 0.42 (0.23-0.64) | 0.58 (0.39-0.74) |
| `llama3.1-8b_zero_shot` | `cues_missing` * | 0 / 0 / 0 / 15 | NA | NA | 1.00 (0.80-1.00) |
| `llama3.1-8b_zero_shot` | `cues_present` | 8 / 11 / 1 / 15 | 0.89 (0.57-0.98) | 0.42 (0.23-0.64) | 0.58 (0.39-0.74) |
| `llama3.1-8b_zero_shot_r0` | `cues_missing` * | 0 / 0 / 0 / 15 | NA | NA | 1.00 (0.80-1.00) |
| `llama3.1-8b_zero_shot_r0` | `cues_present` | 9 / 15 / 0 / 11 | 1.00 (0.70-1.00) | 0.38 (0.21-0.57) | 0.42 (0.26-0.61) |
| `llama3.1-8b_few_shot_r0` | `cues_missing` * | 0 / 1 / 0 / 14 | NA | 0.00 (0.00-0.79) | 0.93 (0.70-0.99) |
| `llama3.1-8b_few_shot_r0` | `cues_present` | 7 / 12 / 2 / 14 | 0.78 (0.45-0.94) | 0.37 (0.19-0.59) | 0.54 (0.35-0.71) |

## Evidence spans

Each quote the model gives is checked for an exact (whitespace-normalized, case-sensitive) match in the note. Shown as verified / given. **Grounded recall** is the share of gold-`yes` notes the model called `yes` with a verified quote (95% Wilson CI); a bad quote can only lower it.

| config | on `yes` answers | on `no` answers | grounded recall |
|---|---|---|---|
| `llama3.1-8b_few_shot` | 14 / 19 | 0 / 0 | 0.56 (0.27-0.81) |
| `llama3.1-8b_zero_shot` | 15 / 19 | 0 / 0 | 0.67 (0.35-0.88) |
| `llama3.1-8b_zero_shot_r0` | 21 / 24 | 0 / 0 | 0.78 (0.45-0.94) |
| `llama3.1-8b_few_shot_r0` | 15 / 20 | 1 / 1 | 0.44 (0.19-0.73) |

## Model comparisons (exact McNemar, Holm-adjusted; pre-named pairs)

Counts are notes that only A or only B got right. Pairs with Holm p ≥ 0.05 should be called comparable.

How the test works, in plain terms:

- It ignores notes that both models got right or both got wrong, and looks only at the notes where they disagree.
- If one model wins most of those notes, it is probably really better. If the split is close to even, the difference could just be luck.
- **p** is the chance of a split at least this lopsided if the two models were really equally good. Below 0.05 counts as a real difference.
- **Holm p** raises the bar, because we compare many pairs. The more tests you run, the more likely one passes by luck.

| A | B | only A right | only B right | p | Holm p |  |
|---|---|---|---|---|---|---|
| `llama3.1-8b_zero_shot` | `llama3.1-8b_few_shot` | 4 | 4 | 1.000 | 1.000 | comparable |

## How to read this

- **Sensitivity** (= recall): share of gold-`yes` notes the model called `yes`.
- **PPV** (precision): share of the model's `yes` calls that are gold `yes`.
- **Specificity**: share of gold-`no` notes the model called `no`.
- **F1**: harmonic mean of sensitivity and PPV (point estimate only).
- **Wilson CI**: a 95% interval for a proportion that behaves well with small counts.
- **McNemar**: tests whether two models differ on the same notes. Holm adjusts for testing many pairs.
- Accuracy is not reported. With mostly-`no` gold labels, a model that always says `no` would look accurate while finding nothing.
- Small sample: 50 notes, 9 gold positives. Intervals are wide and single-note changes move the point estimates a lot.
