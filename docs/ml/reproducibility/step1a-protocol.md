# Step 1a: validation protocol

Date: 2026-10-17. Paths are relative to `ml/`.

This protocol was written, and its code fixed, **before** any result under the
new split was inspected. Results were added afterwards.

## Frozen split

- Seed: `DEFAULT_SPLIT_SEED = 20261017` (`src/data.py`), CLI `--split-seed`.
  Separate from `RANDOM_STATE = 42`, which still drives models, CV and
  subsampling. The seed is not to be changed because the metrics look worse.
- Strategy: `train_test_split(test_size=0.20, stratify=TARGET, random_state=split_seed)`
  on the 307,511 labelled applicants.
- The held-out 20% is called the **frozen holdout**, not an untouched test set:
  the boosting hyperparameters were chosen in earlier work by looking at a
  different (seed 42) validation split, and ~80% of that split's rows now sit in
  this split's training data. No tuning happens in this project round; residual
  optimism from those earlier choices cannot be ruled out.
- Target rates and row counts per partition are recorded in `results.json`
  (`config.n_train`, `n_holdout`, `positive_rate_train`, `positive_rate_holdout`).

## Fold-local feature selection

IV selection (`IVSelector`, first step of the scorecard pipeline) is refitted on
the training rows of every CV fold. The final scorecard fit selects from all of
the training partition and never sees the holdout. Selection parameters:
`min_iv=0.02`, `max_iv=0.60` (flag only), `top_n=30`.

Regression tests (`tests/test_protocol.py`) measure leakage rather than check
structure: on pure-noise labels, fold-local selection gives CV AUC < 0.54 while
the previous protocol (select on all labels, then CV) gives > 0.55. Observed in
the prototype: about 0.47 vs 0.58-0.60.

## CV folds and how out-of-fold predictions will be produced (used by 1b)

- One splitter for every cross-validated number: `cv_splitter()` =
  `RepeatedStratifiedKFold(n_splits=5, n_repeats=2, random_state=42)`.
- Within a repeat, each applicant is in exactly one validation fold and in the
  training set of the other four; the two repeats use different shuffles.
  Tested in `tests/test_protocol.py::TestCvFolds`.
- An applicant's two out-of-fold predictions therefore come from two models
  that never trained on that applicant (their training sets differ and overlap).
  1b will average the two to one score per applicant before fitting calibrators.

## Attribution of changes

The new CV protocol and the new split both change the numbers, so three runs are
recorded: (a) Step 0 (seed 42, selection outside CV); (b) seed 42 with fold-local
selection; (c) new seed with fold-local selection (the new baseline). A scorecard
-only diagnostic with the new seed and the old selection protocol is also
recorded. The Step 0 record (`step0-baseline.md`) is not overwritten.

## Results (appended after the runs; protocol code unchanged since this file was written)

Same pinned environment as Step 0 (`requirements-lock.txt`), features from the
cache verified bit-identical to a rebuild. All three runs produced every
expected artifact and no stage errors.

| Run | Split seed | Selection | Scorecard CV AUC | Scorecard holdout AUC | XGBoost CV AUC | XGBoost holdout AUC |
|---|---|---|---|---|---|---|
| Step 0 | 42 | outside CV | 0.7500 ± 0.0035 | 0.7516 | 0.7812 ± 0.0034 | 0.7842 |
| (b) | 42 | fold-local | 0.7500 ± 0.0035 | 0.7516 | 0.7812 ± 0.0034 | 0.7842 |
| **(c) new baseline** | **20261017** | fold-local | 0.7506 ± 0.0057 | **0.7490** (CI 0.7418-0.7561) | 0.7825 ± 0.0051 | **0.7799** (CI 0.7731-0.7864) |
| diagnostic | 20261017 | outside CV | 0.7506 ± 0.0057 | (same final model) | not run | not run |

Partitions (run c): 246,008 train / 61,503 frozen holdout; positive rate 8.07%
in both (full population 8.07%).

### What changed, and what did not

- **The corrected CV protocol had no measurable effect here.** Seed 42:
  fold AUCs differ from Step 0 by at most 0.0002. New seed: CV AUC with
  selection outside vs inside CV differs by +0.00001. Reason: each fold trains
  on ~197k rows, so IV rankings are stable. Per-fold selection overlaps the
  full-training selection in 29-30 of 30 features (fold 0 swapped
  INS_UNDERPAID_RATE for CC_DRAWINGS_MEAN, so the selection really is
  fold-local). The protocol fix is correct in principle and is guarded by tests;
  on this dataset it does not move the numbers.
- **The new split moved the holdout numbers, not the CV numbers.** Holdout AUC
  fell 0.0026 (scorecard) and 0.0043 (XGBoost) versus the seed-42 split, while CV
  means moved up 0.0006 and 0.0013. The XGBoost seed-42 holdout CI
  (0.7779-0.7907) contains the new point estimate (0.7799), and the bootstrap
  CI half-width is about 0.007, so the difference is within sampling variation
  of a 61,503-row holdout. It does not show that the model got worse. The new
  CV standard deviations are larger (0.0057 / 0.0051 vs 0.0035 / 0.0034); not
  investigated further.
- XGBoost train/holdout gap: +0.0357 (train AUC 0.8156), versus +0.0304 before.
- Downstream figures under the new split (provisional until calibration and
  the policy layer are redone): models disagree on 9.2% of applicants;
  XGBoost-only cell default rate 18.75%, scorecard-only 8.83%; rank correlation
  0.888; approved-book default rate 5.02%; review precision at 15% capacity
  25.4%; recall 47.1%; lift 3.14x.
- Still unexplained: Step 0's XGBoost 0.7842 vs the previously documented 0.7848 (see
  `step0-baseline.md`). Unrelated to this step.

The seed-42 holdout is no longer used for reporting. From here on the numbers of
record are run (c), and published figures are taken from it.

## CV variability check (added after review)

The larger CV standard deviation under the new seed (0.0057 / 0.0051 vs
0.0035 / 0.0034) was checked, not assumed to be noise.

- Fold sizes and positive counts are identical in every fold of every run:
  about 49,201 rows and 3,972 positives per validation fold (stratified).
- The repeat means barely differ (scorecard 0.7505 vs 0.7507, XGBoost 0.7821 vs
  0.7829). The extra spread comes from one repeat: its within-repeat SD is 0.0089
  (scorecard) / 0.0077 (XGBoost) against 0.0015 / 0.0022 for the other. Under
  seed 42 the two repeats had 0.0033 / 0.0045 (scorecard) and 0.0025 / 0.0047
  (XGBoost).
- With 3,972 positives per fold, the Hanley-McNeil approximation (my
  calculation, approximate) gives an expected sampling SD of a single fold's AUC
  of about 0.0046 at AUC 0.75 and 0.0044 at 0.78. The old values sit below that
  and the new ones above; both are consistent with ordinary sampling variation.
  An SD estimated from five folds is itself noisy, as the 0.0089 vs 0.0015
  repeats show.
- Definition: the reported "std" is `np.std` (ddof=0) over the 10 fold AUCs
  pooled across repeats. It describes fold-to-fold spread, not uncertainty of the
  mean: folds share ~75% of their training rows, so SD / sqrt(10) is not a valid
  standard error. 1b adds the per-repeat means next to it.

Conclusion: no evidence of instability; no change to the split or the folds.
