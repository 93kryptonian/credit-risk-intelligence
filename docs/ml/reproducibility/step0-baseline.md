# Step 0: baseline reproduction record

Date: 2026-10-17. Paths are relative to `ml/`.

Command (full run, rebuilt from the CSVs):
`python credit_risk_model.py --data-dir <competition CSVs> --output-dir artifacts/baseline_pinned`

Environment: Python 3.11.14, pandas 2.2.2, numpy 1.26.4, scikit-learn 1.9.1,
xgboost 2.1.4, shap 0.49.1, pyarrow 21.0.0, scipy 1.17.1 (full list:
`requirements-lock.txt`).

| Quantity | Previously documented | This run |
|---|---|---|
| Scorecard validation AUC | 0.7516 | 0.7516 |
| Scorecard CV AUC | 0.7500 ± 0.0035 | 0.7500 ± 0.0035 |
| XGBoost validation AUC | 0.7848 | 0.7842 |
| XGBoost validation AUC, 95% bootstrap CI | 0.7785–0.7914 | 0.7779–0.7907 |
| XGBoost CV AUC | 0.7815 ± 0.0036 | 0.7812 ± 0.0034 |
| Applicants / numeric features / scorecard features | 307,511 / 218 / 30 | 307,511 / 218 / 30 |
| Target rate (train / valid) | 8.07% | 8.07% / 8.07% |
| Models disagree on | 9.4% | 9.2% |

Acceptance gate (validation AUC within ±0.005): passed for both models.

**Unexplained difference.** The XGBoost validation AUC is 0.0006 below the
documented value. The first run (xgboost 3.2.0) and the pinned run (xgboost
2.1.4) gave identical AUCs, so the XGBoost version does not explain it. The
environment that produced the documented figure was not recorded, and no
cause has been established. Published figures use the later run of record
(`step1a-protocol.md`, run (c)).

Checks closed in this step:
- Feature cache: the parquet cache is bit-identical to a fresh rebuild
  (307,511 x 236), and a `--use-cache` run reproduced both AUCs exactly.
- SHAP: runs; `shap_importance.csv` has 218 rows, all finite.
- XGBoost built-in contributions (`pred_contribs`) work under the pin.
- Tests: 57 pass; ruff clean.

Environment faults found in the first (unpinned) run:
- pyarrow 26 requires NumPy 2, which broke the feature cache.
- xgboost 3.x with shap 0.49.1 failed in the SHAP stage ("could not convert
  string to float: '[5E-1]'"). Every shap release that handles xgboost 3
  requires NumPy 2, so xgboost was pinned to 2.1.4 instead.
