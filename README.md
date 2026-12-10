# CreditRisk Intelligence

Explainable credit scoring and decision intelligence, built on the public
[Home Credit Default Risk](https://www.kaggle.com/competitions/home-credit-default-risk)
dataset.

The goal is a decision-support platform: calibrated probability of default
(PD) from versioned models, a deterministic and versioned decision policy, a
capacity-limited manual-review queue, portfolio analytics, monitoring and an
audit trail. It is a portfolio project on public data, not an operational
lending system.

## Status

| Part | Status |
|---|---|
| Offline modelling pipeline (`ml/`) | Implemented and tested |
| ML library: installable package, feature contract, verified model bundles, PD scoring (Phase 1 Batch 1) | Implemented and tested; awaiting owner review. See [model bundle and scoring contract](docs/ml/model-bundle.md) |
| Platform design (`docs/`) | Written (Phase 0) |
| Backend API, decision engine, database, frontend | **Not implemented**. See the [roadmap](docs/product/scope-and-roadmap.md) |

## Modelling approach

- **Scorecard (champion candidate):** WOE binning and logistic regression on
  30 features. It is scaled to points (base 600, PDO 20), so a reviewer can
  add up every contribution by hand.
- **XGBoost (nonlinear challenger):** 218 features, with capacity deliberately
  constrained. Tree contributions and SHAP provide the explanations.
- **LightGBM (optional):** a challenger only if experiments justify it.
- **Calibration:** Platt or isotonic, chosen per model by nested
  cross-fitting on training rows only. The chosen method is then evaluated
  once on a frozen holdout.

No final production champion has been selected. Selection follows the
reproducible evaluation in [evaluation strategy](docs/ml/evaluation-strategy.md):
ROC-AUC, PR-AUC, calibration, Brier score, Precision@K, Recall@K, lift,
stability and operational complexity.

In the platform design, decisions are separate from the models. Risk bands
and APPROVE / REFER / DECLINE outcomes come from a versioned policy, not from
a model threshold. No adverse decision is automated: every decline goes to a
human reviewer. No language model is involved in scoring, decisions or reason
codes.

## Results of record

These figures come from the frozen 61,503-row holdout (split seed 20261017,
default rate 8.07%). Full records are in
[`docs/ml/reproducibility/`](docs/ml/reproducibility/).

| Model | CV AUC (5x2) | Holdout AUC (95% CI) | Calibrated ECE | Brier (calibrated) | Calibration |
|---|---|---|---|---|---|
| Scorecard | 0.7506 ± 0.0057 | 0.7490 (0.7418–0.7561) | 0.0037 | 0.0688 | Platt |
| XGBoost | 0.7825 ± 0.0051 | 0.7799 (0.7731–0.7864) | 0.0027 | 0.0664 | Platt |

Known model-quality issue: the scorecard is miscalibrated in 7 of 19
population segments on the holdout, compared with 1 of 19 for XGBoost. Both
models overpredict for applicants under 30. The details are in
[step1b-results.md](docs/ml/reproducibility/step1b-results.md).

These are offline metrics on a historical dataset. They are not production
outcomes.

## Repository layout

```
.
├── ml/                          # offline modelling pipeline
│   ├── src/creditrisk_ml/       # installable package `creditrisk-ml`
│   │   ├── config.py            # seeds, IV selection, PipelineConfig
│   │   ├── data.py              # chunked I/O, history aggregation, grain checks,
│   │   │                        # data fingerprint, point-in-time scan, feature cache
│   │   ├── features.py          # business features, segments, shared derivation
│   │   ├── woe.py               # WOE binning, IV selection, points scorecard
│   │   ├── models.py            # model builders, repeated CV, contributions, SHAP
│   │   ├── calibration.py       # nested cross-fitted calibration, holdout metrics
│   │   ├── evaluation.py        # stability, segment, capacity and scenario analysis
│   │   ├── contract.py          # feature contract: inputs, order, dtypes, validation
│   │   ├── bundle.py            # model bundle export and verified loading
│   │   ├── inference.py         # PDScorer: calibrated PD, batch and single
│   │   ├── training.py          # training workflow (run_training)
│   │   └── cli.py               # `creditrisk-train`
│   ├── tests/                   # pytest suite on synthetic data
│   ├── requirements*.txt        # exact pins (Python 3.11) and the recorded lockfile
│   └── pyproject.toml, pytest.ini
├── docs/                        # architecture, product, ML, API, database, engineering
└── .github/workflows/tests.yml  # CI: install package, ruff, pytest with coverage
```

Design documents:
[requirements](docs/product/product-requirements.md) ·
[roadmap](docs/product/scope-and-roadmap.md) ·
[current state](docs/architecture/current-state-assessment.md) ·
[high-level design](docs/architecture/high-level-design.md) ·
[low-level design](docs/architecture/low-level-design.md) ·
[decision engine](docs/architecture/decision-engine.md) ·
[data architecture](docs/architecture/data-architecture.md) ·
[deployment and monitoring](docs/architecture/deployment-architecture.md) ·
[decision log](docs/architecture/decisions.md) ·
[modelling strategy](docs/ml/modeling-strategy.md) ·
[model bundle and scoring](docs/ml/model-bundle.md) ·
[evaluation](docs/ml/evaluation-strategy.md) ·
[API contracts](docs/api/api-contracts.md) ·
[database](docs/database/database-design.md) ·
[testing](docs/engineering/testing-strategy.md) ·
[security and privacy](docs/engineering/security-and-privacy.md)

## Getting started

Requires Python 3.11.

```bash
git clone https://github.com/93kryptonian/credit-risk-intelligence.git
cd credit-risk-intelligence/ml
python3.11 -m venv .venv && source .venv/bin/activate
pip install -e ".[train,dev]"
```

The core package (scoring only) needs numpy, pandas, scikit-learn, scipy and
xgboost. The `train` extra adds SHAP, pyarrow and matplotlib; `dev` adds
pytest and ruff. All versions are pinned exactly, because bundles refuse to
load under different numpy, pandas or xgboost versions.

### Tests and lint

The tests use synthetic data and do not need the Kaggle files.

```bash
pytest
ruff check src/ tests/
```

### Data

The dataset is not included in this repository. Download it from the
[competition data page](https://www.kaggle.com/competitions/home-credit-default-risk/data),
accept the competition rules, and unzip the CSVs into
`ml/home-credit-default-risk/`. That path is git-ignored.

### Running the pipeline

Run these from `ml/`:

```bash
creditrisk-train --sample 30000                     # fast run on a sample
creditrisk-train --output-dir artifacts             # full run
creditrisk-train --use-cache                        # reuse the feature cache if its key matches
creditrisk-train --help
```

A run writes `results.json`, scorecard points, feature importance, segment
performance, calibration and scenario files, `point_in_time.json`, two model
bundles under `bundles/<model_id>/<version>/`, their manifest digests in
`bundle_digests.json`, and a training-serving parity check on the whole
holdout in `serving_parity.json`. It exits with status 2 if parity fails.
Generated artifacts are git-ignored.

### Scoring

```python
from creditrisk_ml import load_bundle, PDScorer

bundle = load_bundle("artifacts/bundles/scorecard-calibrated/1.0.0",
                     expected_manifest_sha256="<digest from a trusted source>")
results = PDScorer(bundle).score(applications)   # pandas DataFrame, one row per application
results[0].pd, results[0].out_of_range_features
```

The loader checks the manifest against the digest you supply, then every
file, before parsing anything. The scorer returns a calibrated PD with model
and contract versions. It makes no decision: bands and approve, refer or
decline belong to the decision policy, which is not implemented yet.

## Design choices

- **No imputation.** Missingness here is structured, not random. WOE gives
  missing values their own bin, and the trees learn a split direction for
  them.
- **Sentinel values are fixed, not dropped.** `DAYS_EMPLOYED == 365243` is
  replaced by a missing value plus a flag, because dropping it would lose
  real signal.
- **Monotonic WOE bins by construction.** A scorecard a human defends must
  never score higher utilisation as lower risk.
- **High IV triggers a provenance review, not automatic exclusion.**
  Leakage depends on when a value was known, not on how predictive it is.
- **Class weighting instead of oversampling or SMOTE.** It avoids
  duplicated rows across CV folds and synthetic applicants that could not
  exist. The resulting probability shift is corrected by calibration.
- **Gender is excluded.** `--keep-gender` was meant to quantify the cost of
  the exclusion, but it currently has no effect: `CODE_GENDER` is a text
  column and model inputs are numeric only. Fixing it belongs with the
  categorical-feature work.
- **Reason codes come from scorecard points.** They are deterministic and
  can be checked by hand.

## Known limitations

1. **The validation split is random, not out-of-time.** The dataset has no
   absolute dates, so the frozen holdout is a stratified random split.
2. **No reject inference.** Outcomes exist only for historically approved
   loans, so calibrated PDs say nothing reliable about rejected applicants.
3. **No formal fairness audit yet.** Gender is excluded, but proxy effects
   through correlated features have not been tested.
4. **Categorical features are unused.** Model inputs are numeric only.
5. **Scenario figures are illustrative.** Monetary outputs in neutral
   currency units come from labelled assumptions in `BusinessAssumptions`
   (`ml/src/creditrisk_ml/evaluation.py`). They are not measured results.

## License

The code is released under the [MIT License](LICENSE).

The Home Credit Default Risk dataset is not included and is not covered by
this license. It belongs to its provider and is used under the Kaggle
competition rules. Download and use it under those terms.
