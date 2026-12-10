# Step 1b: calibration protocol

Date: 2026-10-17. Written before the calibration code. Paths are relative to `ml/`.

Goal: turn each model's score into a probability of default (PD) that means what
it says, choose the calibration method without looking at the frozen holdout H,
and evaluate it on H once. T = the 246,008 training rows, H = the 61,503-row
frozen holdout. H's labels appear in exactly one place (stage C, evaluation).

Notation: S = scorecard pipeline (fold-local IV selection + WOE + logistic
regression), B = XGBoost. Raw scores: S gives the **official integer score**
(base + sum of integer bin points); B gives its raw predicted
probability.

## Stages and what is visible at each

| Stage | Purpose | Rows whose labels are used | Rows scored |
|---|---|---|---|
| A. Nested selection | Choose Platt vs isotonic per model | T only | each T row, by a pipeline that never saw its label |
| B. Final calibrator | Fit the chosen method | T only (OOF scores) | none |
| C. Evaluation | Judge it, once | H (metrics only) | H |

## Stage A: choosing the method with nested cross-fitting

The problem with a plain KFold over an existing OOF table: the base model that
produced the score of a calibrator-training row j was trained on rows that
include the calibrator's held-out rows, so labels of the held-out rows leak into
the scores the calibrator learns from. The nested design removes that.

1. Outer partition of T: `StratifiedKFold(5, shuffle=True, random_state=1042)`
   (= RANDOM_STATE + 1000, deliberately not the repeat partitions of
   `cv_splitter`). Outer fold O_m, outer-training set T_m = T minus O_m
   (about 196,806 rows).
2. Inside each T_m, inner `StratifiedKFold(5, shuffle=True, random_state=1043+m)`.
   Fit the base model on each inner-training part and score the inner-held-out
   part: inner OOF scores for every row of T_m, from models that never saw that
   row. For S, each inner model is a full pipeline (it re-selects features) and its
   own points table gives the integer score.
3. Fit Platt and isotonic on (inner OOF score, label) of T_m. Labels used: T_m
   only.
4. Fit the base model on all of T_m, score O_m, apply each calibrator. These are
   outer predictions for O_m. The pipeline that produced them (base model and
   calibrator) never saw any label in O_m.
5. Collect outer predictions for all T rows, per method. Compare Platt and
   isotonic on log loss, Brier and ECE, pooled and per outer fold.
6. **Pre-stated rule** (fixed now, before any run): choose isotonic only if it
   has lower log loss than Platt in at least 4 of the 5 outer folds *and* lower
   pooled ECE; otherwise Platt (fewer parameters, smooth). The 5 per-fold
   differences are descriptive; the folds share training data, so no
   significance test is claimed.

Cost: 5 x (5 inner + 1) = 30 fits per model, one outer repetition. Estimated
under 10 minutes in total.

## Stage B: the final calibrator

- Raw scores for T come from the existing 5x2 CV (`cv_splitter`, seed 42): each
  applicant has two out-of-fold scores, each from a model that did not train on
  that applicant. They are averaged to **one score per applicant** (mean of the
  two integer scores for S, mean of the two probabilities for B) so repeats are
  not treated as separate applicants.
- Fit the chosen method on those 246,008 (score, label) pairs. No H row is used.
- Fit the final base model on all of T; the calibrator maps its scores. Known
  mismatch, stated: the calibrator learned from models trained on 80% of T, the
  final model on 100%. Stage C is what tests whether this matters.
- The dependence between OOF scores (shared training data across folds and
  repeats) is acknowledged: rows of the OOF table are not independent samples,
  so no standard error or confidence interval is computed from that table.

## Scorecard input

The scorecard calibrator takes the integer score produced by one function,
`scorecard_total_points(pipeline, X)`, the same one serving will use. A parity
test must show it equals `base_score + sum(points)` from
`scorecard_applicant_points` on sample rows including missing values, values on
bin edges, and features absent from the points table. Fold-model integer scores
share a nominal scale (PDO 20, base 600) but their points tables differ
slightly per fold; pooling them assumes the fold models are near-exchangeable.
This is checked by comparing the score distributions of the folds.

## Stage C: evaluation on H (once)

For S and B report raw versus calibrated, both methods side by side (the
unchosen one is informational only):

- Brier score, log loss, ECE (10 equal-count bins), calibration intercept and
  slope, mean predicted PD vs observed default rate, reliability table and plot.
- Calibration by risk band (PD deciles), and by the existing segments
  (`build_segments`).
- AUC three ways for S: raw probability, integer score, calibrated PD. For B: raw
  vs calibrated. Platt on a continuous, strictly increasing score preserves
  ranking, so any AUC change there must be explained; ties from the integer
  score or from isotonic can change AUC and are measured, not assumed away.
- Uncertainty: bootstrap over H rows (400 resamples) for every metric above.
  Valid conditional on the fitted models; it does not capture training
  variability, and that is stated next to the intervals.

### Reporting and flags (fixed now; revised after review)

The 5% mean-PD criterion is a **prespecified warning threshold, not a pass/fail
gate**, and calibration is never declared successful because it passes.

Required for each model, raw vs calibrated, both methods side by side:

1. Mean predicted PD vs observed default rate on H, reported as observed minus
   predicted (positive = underprediction, negative = overprediction) and as a
   relative difference, with a bootstrap interval for the difference.
2. Brier score, log loss, ECE, calibration intercept and slope, the reliability
   table by PD decile, and segment-level results, each with bootstrap intervals.
3. Bootstrap intervals use **paired resampling**: every variant (raw, Platt,
   isotonic) is scored on the same resampled holdout rows, and differences
   between variants get their own intervals. The intervals are conditional on the
   fitted models and do not capture training-data or model-fitting variability.

Flags, reported with the results and never silently changed:

- |relative mean-PD difference| above 5%;
- ECE above 0.01;
- a PD decile or segment whose observed rate lies outside the bootstrap interval
  of its predicted mean (material miscalibration).

If the method chosen in stage A is flagged, the report says so and shows the
reliability table. The unchosen method's holdout result is informational and
cannot be substituted, because switching after seeing H would make the choice
test-driven. Any third approach (for example refitting the base model without
class weighting, or beta calibration) needs approval before it is tried. The
Platt-vs-isotonic selection rule is unchanged.

Not established, and stated beside every PD: calibration here holds for
applicants like the historically approved population that produced the labels.
It says nothing reliable about rejected applicants or about incomplete records.

## Tests to write with the code

- **OOF integrity:** a model that memorises its training rows scores about 0.5
  AUC out-of-fold on noise labels but about 1.0 in-sample.
- **Nested isolation (tripwire):** pass H's labels as an object that raises if
  read; stages A and B must complete without touching it.
- **Negative control:** on noise features and labels, calibrated PD must not beat
  the constant base-rate predictor on log loss.
- **Positive control:** on synthetic data with known true probabilities and a
  distorted score, Platt and isotonic recover them within tolerance.
- **Determinism:** same seeds, same outputs.
- **Ranking:** Platt preserves AUC on a continuous strictly monotonic score;
  isotonic and integer-score ties are measured.
- **Parity:** `scorecard_total_points` vs `scorecard_applicant_points` as above.

## Small related changes (proposed, minor)

- `repeated_cv_auc` also returns the OOF scores and per-repeat means, with the
  fold-AUC spread labelled as fold-to-fold SD (the current ddof=0 value is kept
  so earlier numbers stay comparable).
- Probabilities are clipped to [1e-4, 1 - 1e-4] before log loss; isotonic output
  is floored/capped there too.
- `LogisticRegression(penalty="l2")` emits a scikit-learn deprecation warning
  (removal in 1.10); Platt will be written without the deprecated argument.
  The scorecard's own use is left for a separate change.

## What stays out of this step

No Expected Loss, policy, fairness, scoring-service or app work. The raw models
and the Step 0 / 1a baselines stay as the comparison point.
