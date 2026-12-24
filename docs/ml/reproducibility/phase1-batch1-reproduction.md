# Phase 1 Batch 1: reproduction of the run of record

Date: 2026-12-11. Code: `ml/src/creditrisk_ml` (Phase 1 Batch 1 working tree on
top of commit `f731720`, uncommitted at run time). Run output:
`ml/artifacts/run-of-record/` (local, git-ignored, not committed).

## Purpose

Roadmap acceptance criterion 2: after the move to the installable package, a
full pipeline run in the pinned environment must reproduce the run of record
([step1b-results.md](step1b-results.md)). That means a holdout AUC of 0.7490
for the scorecard and 0.7799 for XGBoost, and a calibrated ECE of 0.0037 and
0.0027, each within ±0.0005. The published figures are not changed by this
record.

## Run

```
creditrisk-train --data-dir <competition CSVs> --output-dir artifacts/run-of-record
```

- **Configuration.** Defaults throughout: split seed 20261017, model seed 42,
  5x2 repeated stratified CV, 10 WOE bins, IV selection unchanged.
- **Data.** The seven competition CSVs, read in place. Combined fingerprint
  `936cc025…f2af74`, with per-file SHA-256 values in `results.json`.
- **Features.** Rebuilt from the raw CSVs, not from a cached matrix.
- **Environment.**
  - Library versions as pinned: numpy 1.26.4, pandas 2.2.2, scikit-learn
    1.9.1, scipy 1.17.1, xgboost 2.1.4.
  - Python 3.11.7 (CPython, macOS arm64). This is an environment
    deviation: the lockfile records Python 3.11.14, the patch release the
    record was produced on. The results below are bit-identical anyway.
- **Scope of the evidence.** One run, on one machine, compared with the
  original run on the same platform family. It shows that the code change
  preserved the results. It does not show that results are identical on
  other operating systems, CPU architectures or library builds.
- **Runtime.** 579 s; the original run took 4,172 s.
- **Exit status.** 0. All expected artifacts were written.
- **Rows.** 246,008 training and 61,503 holdout (positive rate 8.07%).
  Model features: 218 for XGBoost and 30 for the scorecard.

## Primary metrics (acceptance criterion 2)

| Metric | Published | This run | Difference | Within ±0.0005 |
|---|---|---|---|---|
| Scorecard holdout AUC | 0.7490 | 0.749018 | +0.000018 | Yes |
| XGBoost holdout AUC | 0.7799 | 0.779890 | -0.000010 | Yes |
| Scorecard calibrated ECE | 0.0037 | 0.003701 | +0.000001 | Yes |
| XGBoost calibrated ECE | 0.0027 | 0.002729 | +0.000029 | Yes |

The differences above are rounding in the published four-decimal figures.
Against the original run's full-precision output, the values are identical
(next section).

## Full-precision comparison with the original run output

The original run's local output (`artifacts/step1b/` in the development
repository, read only) was compared field by field with this run's
`results.json` and CSV files:

- **`results.json`.** 770 numeric fields appear in both runs, and 763 of them
  are exactly identical. That includes the CV fold AUCs, the holdout AUCs and
  their bootstrap intervals, and every calibrated and uncalibrated
  probability metric. The 7 that differ:
  - **Runtime** (`runtime_seconds`).
  - **Six integer-score AUC fields** (`integer_score` and `integer_score -
    raw`). The original artifacts still contain the sign-reversed values
    (0.2510) that [step1b-results.md](step1b-results.md) documents as a fixed
    reporting bug. This run has the corrected values that the record reports:
    0.74897, and a difference of -0.00005 [-0.00037, +0.00027].
- **CSV files.** `scorecard_points.csv` (210 bins), the 19-row
  `calibration_segments_scorecard.csv` and `calibration_selection_boosting.csv`
  are identical. `calibration_holdout_metrics.csv` differs only in the same
  integer-score rows.

Further checks against the record:

- **Calibration method.** Platt for both models; isotonic won the log-loss
  condition in 0 of 5 outer folds for the scorecard and 1 of 5 for XGBoost,
  as recorded.
- **Calibration flags.**
  - Scorecard: 3 of 10 PD deciles and 7 of 19 segments flagged.
  - XGBoost: 0 deciles and 1 segment (age under 30) flagged.
  - Both as recorded.
- **Secondary metrics, informational.**
  - CV AUC: 0.750643 ± 0.005718 for the scorecard and 0.782512 ± 0.005108
    for XGBoost; published as 0.7506 ± 0.0057 and 0.7825 ± 0.0051.
  - Calibrated Brier: 0.068772 for the scorecard and 0.066382 for XGBoost;
    published as 0.0688 and 0.0664.

**Conclusion.** The package move, the dependency split and the new bundle,
contract and parity stages did not change the methodology's output.

## Training-serving parity (acceptance criterion 3)

The check ran on all 61,503 holdout rows, from raw contract inputs through
the serving path. The serving path loads the bundle from disk, verifies its
digest, validates the inputs, derives the features with the shared code and
uses the JSON model and calibrator. Its output was compared with the
training-time pipeline and calibrator.

| Model | Rows | Feature matrix | Max abs. raw-output diff | Max abs. PD diff | Passed |
|---|---|---|---|---|---|
| Scorecard | 61,503 | Identical (values, missing positions, dtypes, order) | 0 (integer points, tolerance 0) | 0.0 (tolerance 1e-9) | Yes |
| XGBoost | 61,503 | Identical | 0.0 (tolerance 1e-9) | 0.0 (tolerance 1e-9) | Yes |

Calibrated holdout PD ranges from 0.0034 to 0.6912 for the scorecard and
from 0.0011 to 0.7803 for XGBoost.

A separate check loaded both bundles in a fresh process with the digests from
`bundle_digests.json`, scored 1,000 rows and confirmed that `score_one` equals
the batch result. This is a smoke check, not part of the criterion.

## Point-in-time scan (acceptance criterion 7)

| Table | Column | Rule | Rows with a value | After application |
|---|---|---|---|---|
| bureau | `DAYS_CREDIT` | event | 1,716,428 | 0 |
| bureau | `DAYS_CREDIT_ENDDATE` | contractual | 1,610,875 | 602,603 (37.4%; planned end dates, allowed) |
| bureau_balance | `MONTHS_BALANCE` | event | 27,299,925 | 0 |
| previous_application | `DAYS_DECISION` | event | 1,670,214 | 0 |
| installments_payments | `DAYS_ENTRY_PAYMENT` | event | 13,602,496 | 0 |
| installments_payments | `DAYS_INSTALMENT` | contractual | 13,605,401 | 0 |
| credit_card_balance | `MONTHS_BALANCE` | event | 3,840,312 | 0 |
| POS_CASH_balance | `MONTHS_BALANCE` | event | 10,001,358 | 0 |

No event timestamp falls after the application. This confirms what the
dataset's construction implied; it does not make out-of-time validation
possible.

## Bundles produced

| Bundle | Files | Size | Manifest SHA-256 |
|---|---|---|---|
| `scorecard-calibrated/1.0.0` | 6 | 124 KB | `6c0f2ab8bce1e1fe445e1ecd94c67b1c0ea8869c2fb98aa4f03ba619af460141` |
| `xgb-calibrated/1.0.0` | 5 | 892 KB | `85fb796043683ad6eebd98cc25467a40ffd358cbdde5095bced1cf8b010da099` |

These bundles were built from an uncommitted working tree, and their
metadata records `uncommitted_changes: true`. A registered model version
should be rebuilt from a clean commit: same command, same expected metrics.
The bundles are local artifacts and are not committed.
