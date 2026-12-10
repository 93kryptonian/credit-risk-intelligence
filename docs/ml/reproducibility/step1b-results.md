# Step 1b: calibration results

Date: 2026-10-17 · Code: `ml/src/calibration.py`, including the sign fix below · Run output: `ml/artifacts/step1b/` (local, not committed)
(frozen split seed 20261017, pinned environment, features from the verified
cache). Protocol: `step1b-calibration-protocol.md`. All figures are on the
61,503-row frozen holdout (observed default rate 8.07%) unless stated.
Intervals are paired-bootstrap 95% intervals, conditional on the fitted models;
they do not capture training-data or model-fitting variability.

Population limit, stated beside every PD: calibrated on historically approved
loans only. It says nothing reliable about rejected applicants or incomplete
records.

## Stage A: method selection (training rows only, nested cross-fitting)

Prespecified rule: isotonic only if it beats Platt on log loss in >= 4 of 5
outer folds and has lower pooled ECE; otherwise Platt.

| Model | Isotonic won (log loss) | Pooled log loss platt / isotonic | Pooled ECE platt / isotonic | Chosen |
|---|---|---|---|---|
| Scorecard | 0 of 5 | 0.24872 / 0.24884 | 0.00171 / 0.00074 | **Platt** |
| XGBoost | 1 of 5 | 0.23853 / 0.23863 | 0.00152 / 0.00118 | **Platt** |

The two methods are practically equivalent (log-loss differences ~1e-4);
isotonic had lower pooled ECE in both models but did not win the log-loss
condition, so the rule picked Platt. Per-fold values: `calibration_selection_*.csv`.

## Stage B: final calibrators

Platt, fitted on the 246,008 training rows' out-of-fold scores, averaged over the
two CV repeats to one score per applicant (integer points for the scorecard,
probability for XGBoost); no holdout row used. The final base models are those
fitted on all training rows. Saved in `calibrators.joblib`.

## Stage C: holdout, raw vs chosen (Platt)

| Metric | Scorecard raw | Scorecard Platt | XGBoost raw | XGBoost Platt |
|---|---|---|---|---|
| Mean PD | 42.1% | 7.98% | 39.1% | 8.16% |
| Observed minus predicted | -34.0 pp | +0.10 pp [-0.10, +0.31] | -31.0 pp | -0.09 pp [-0.29, +0.10] |
| Relative difference | -421% | +1.2% [-1.3, +3.7] | -384% | -1.1% [-3.7, +1.2] |
| Brier | 0.2031 | 0.0688 | 0.1820 | 0.0664 |
| Log loss | 0.5929 | 0.2496 | 0.5429 | 0.2394 |
| ECE | 0.3403 | 0.0037 [0.0026, 0.0062] | 0.3098 | 0.0027 [0.0019, 0.0053] |
| Calibration intercept | -2.43 | -0.01 [-0.09, 0.06] | -2.36 | -0.05 [-0.11, 0.02] |
| Calibration slope | 0.98 | 0.99 [0.95, 1.02] | 1.03 | 0.98 [0.96, 1.01] |
| AUC | 0.7490 | 0.7490 | 0.7799 | 0.7799 |

Paired differences (Platt minus raw): Brier -0.134 / -0.116, log loss -0.343 /
-0.304, ECE -0.337 / -0.307 (scorecard / XGBoost); all intervals exclude 0. The
raw models are far from calibrated by construction (class weighting), so these
improvements are expected; the informative numbers are the calibrated ones.

Ranking: Platt leaves XGBoost AUC unchanged (difference +0.00000). For the
scorecard it is -0.00005 [-0.00037, +0.00027]: the integer score has rounding
ties. Isotonic changes AUC by -0.00028 (scorecard) and -0.00023 (XGBoost),
measured as the protocol required. The scorecard's integer score alone has AUC
0.7490 [0.7418, 0.7561].

Reporting bug found and fixed: the first run printed this integer-score AUC as
0.2510 because the points were passed with the wrong sign (higher points = lower
risk); 0.2510 = 1 - 0.7490, so the corrected value is the exact reflection. Only
that reporting row was affected; calibrators, method choice and all other metrics
were not. The artifacts of this run still contain the 0.2510 row; the code and a
regression test are fixed.

## Flags (prespecified warnings, reported as they fired)

- Mean-PD difference above 5%: none (+1.2% and -1.1%, intervals include 0).
- ECE above 0.01: none (0.0037, 0.0027).
- **Scorecard, PD deciles:** 3 of 10 deciles have a gap whose interval excludes 0
  (deciles 3, 4, 8; gaps +0.43, -0.50, +0.84 pp, alternating sign).
- **XGBoost, PD deciles:** 0 of 10 flagged; the top decile is borderline
  (predicted 30.3% vs observed 29.2%, gap -1.05 pp, interval [-2.18, +0.02]).
- **Scorecard, segments: 7 of 19 flagged.** Age 30-40 underpredicted (+0.84 pp),
  40-50 (+0.69 pp), under-30 overpredicted (-1.48 pp); revolving loans
  overpredicted (-0.83 pp); thin-file applicants underpredicted (predicted 5.5%,
  observed 7.9%, +2.4 pp, n=457, wide interval [+0.08, +5.2]); 1-2 history sources
  underpredicted (+1.46 pp).
- **XGBoost, segments: 1 of 19 flagged:** under-30 overpredicted (-1.16 pp).
  The under-30 overprediction appears in both models.

Reading these honestly: with 10 deciles or 19 segments at 95% intervals, about
0.5 and 1 false flags are expected by chance. XGBoost's counts fit that; the
scorecard's do not (its flags are small, but numerous and structured, including the
thin-file group). The scorecard's single global intercept cannot adapt
to segment mix. The recurring under-30 overprediction should be examined in the
age-feature and fairness work (see the roadmap).

## Tests (93 pass, ruff clean)

- OOF integrity: memorising model ~0.5 AUC out-of-fold vs ~1.0 in-sample. Pass.
- Holdout isolation tripwire: labels requested once, after the last calibrator fit. Pass.
- Negative control (noise does not beat the base rate on log loss). Pass.
- Positive control (known distortion recovered: slope within 0.85-1.15, relative
  mean-PD error < 6%, ECE < 0.012; uncalibrated ECE > 0.04). Pass, both methods.
- Determinism, one prediction per training row. Pass.
- Ranking: Platt preserves AUC for a continuous score and keeps an integer
  score's ties; isotonic AUC within 0.02. Pass.
- Selection rule at 5/4/3/0 fold wins and the pooled-ECE condition. Pass.
- Paired bootstrap difference of identical variants is exactly 0. Pass.
- Scorecard points parity, synthetic: vectorised score equals base + per-feature
  points incl. missing values, bin-edge values, features with no missing bin. Pass.
- Scorecard points parity, real data: 300 holdout rows, max absolute difference 0,
  0 rows differing. Pass.
- Orientation regression test for the integer-score AUC. Pass.

## Cost

The estimate of under 10 minutes was wrong: stage A took about 4 minutes for the
scorecard and 59 minutes for XGBoost (whole run 4,172 s). Machine load was about
10 from other processes during the run, which is the probable cause; not isolated.

## What this does and does not show

Supported: on this holdout, both models' PDs match the observed default rate in
aggregate and across deciles, with slope near 1, and ranking is essentially
unchanged. Not supported: calibration within every segment (scorecard in
particular), calibration for rejected applicants, incomplete records, or a later
vintage (no dates exist), and any claim that one 61,503-row holdout settles it.
