# CreditRisk Intelligence

Explainable credit scoring and decision intelligence, built on the public
[Home Credit Default Risk](https://www.kaggle.com/competitions/home-credit-default-risk)
dataset.

**The problem.** A credit analyst reviewing loan applications needs more than a
score. They need to know how likely default is, why, how reliable that is, which
applications deserve attention first, and a record of every judgement made. This
project is a credit-analysis application built around those needs.

An analyst reviews a loan application, sees the estimated
probability of default (PD) in plain language, understands which factors
raise or lower it, works a prioritised review queue, records a recommendation
with notes (and a justification when departing from the system's suggestion),
and sees how the portfolio looks. It combines a web frontend, a backend, a
database and two classical models, a WOE scorecard and XGBoost. It is a
portfolio project on public and synthetic data, not an operational lending
system, and the models never approve or decline anything: analysts decide.

**Not validated for real lending decisions.** The models were trained on a
public competition dataset. No validation on a real lending population, no
fairness audit and no regulatory review has been done. The scorecard uses age
and age-derived features as inputs; age is kept out of reason codes but its
influence stays visible in the explanation. Do not use this application to
make lending decisions.

## Status

| Part | Status |
|---|---|
| Offline modelling pipeline (`ml/`) | Implemented and tested |
| ML core and scoring: installable package, feature contract, verified model bundles, PD scoring | Implemented, tested and committed (branch `phase-1/batch-1-ml-core`). See [model bundle and scoring contract](docs/ml/model-bundle.md) |
| Explanations and reason codes (`ml/`) | Implemented and tested |
| Backend (`backend/`): FastAPI, PostgreSQL, risk rules, review workflow, analytics | Implemented and tested |
| Frontend (`frontend/`): dashboard, applications, risk assessment, analyst workbench, portfolio, model information | Implemented and tested |
| Docker Compose stack | Implemented and verified locally |
| Continuous integration | GitHub Actions runs the `ml`, `backend` and `frontend` jobs on pushes to `main` and `phase-1/*` branches and on pull requests into `main`. The workflow runs are the record of CI results |
| Hosted deployment | Not implemented |

The tests that were run, and their results, are in the
[testing strategy](docs/engineering/testing-strategy.md#6-as-built-mvp-verified-locally-on-2026-12-21).

## Modelling approach

- **Scorecard (champion candidate):** WOE binning and logistic regression on
  30 features. It is scaled to points (base 600, PDO 20), so an analyst can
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

In the application, decisions are separate from the models. A
versioned set of deterministic rules turns the estimated PD into a risk band,
review flags and a *suggestion*; the analyst records the recommendation.
Nothing is decided automatically, in either direction. Explanations come from
the model that produced the number (scorecard points, XGBoost tree SHAP), and
reason codes are rule-based and never include protected attributes. No
language model is involved in scoring, explanation or reason codes.

## What the application does

An analyst signs in and sees a dashboard (applications, pending reviews, risk
mix, trend, recent applications, cases needing attention). They work a
prioritised review queue, open an application and read the applicant, loan and
credit-history details alongside the risk assessment: the estimated probability
of default in plain words, a risk band and credit score, the main reasons, a
chart of every factor that raises or lowers the estimate (factors barred from
reasons stay visible, marked "Not used as a reason"), and a second opinion from
the other model. The analyst takes the case, adds notes, and records a
recommendation. A recommendation that departs from an approve or decline
suggestion needs a reason and a written justification. Every step is kept in
the history, and assessments are never overwritten. Administrators manage users
and the versioned review rules and can read, but not work, cases.

Infrastructure that does not serve the analyst (Kubernetes, Kafka, Redis,
Celery, microservices, an MLOps platform, monitoring stacks) is deliberately
not part of this. Remaining scope and deferred work are in the
[roadmap](docs/product/scope-and-roadmap.md).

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
├── backend/                     # FastAPI service
│   ├── app/                     # routers, services (assessment, workflow, analytics), rules, models
│   ├── migrations/              # Alembic (schema, insert-only triggers)
│   ├── tests/                   # pytest: API, database, scoring integration, workflow
│   ├── Dockerfile, docker-entrypoint.sh
│   └── pyproject.toml           # includes the `creditrisk-admin` command
├── frontend/                    # React, TypeScript, Vite, Tailwind CSS, shadcn/ui
│   ├── src/                     # pages, components, typed API client
│   ├── e2e/                     # Playwright tests of the analyst workflow
│   └── Dockerfile, nginx.conf
├── compose.yaml, .env.example   # PostgreSQL, API, web
├── docs/                        # architecture, product, ML, API, database, engineering
└── .github/workflows/tests.yml  # CI: ml, backend and frontend jobs
```

Design documents:
[requirements](docs/product/product-requirements.md) ·
[roadmap](docs/product/scope-and-roadmap.md) ·
[current state](docs/architecture/current-state-assessment.md) ·
[high-level design](docs/architecture/high-level-design.md) ·
[low-level design](docs/architecture/low-level-design.md) ·
[risk rules and review workflow](docs/architecture/risk-rules-and-review.md) ·
[UI and UX requirements](docs/product/ux-requirements.md) ·
[data architecture](docs/architecture/data-architecture.md) ·
[deployment and operations](docs/architecture/deployment-architecture.md) ·
[decision log](docs/architecture/decisions.md) ·
[modelling strategy](docs/ml/modeling-strategy.md) ·
[model bundle and scoring](docs/ml/model-bundle.md) ·
[evaluation](docs/ml/evaluation-strategy.md) ·
[API contracts](docs/api/api-contracts.md) ·
[database](docs/database/database-design.md) ·
[testing](docs/engineering/testing-strategy.md) ·
[security and privacy](docs/engineering/security-and-privacy.md)

## Run the application

Needs Docker, and a local training run containing `bundle_digests.json` and
`bundles/` (see "Running the pipeline" below). Bundles trained on the competition
dataset stay on your machine: they are mounted read-only and are never part of
an image or the repository.

```bash
cp .env.example .env         # replace every placeholder (.env is git-ignored)
docker compose up --build
```

Open http://localhost:8080 and sign in as `analyst` (or `analyst2`, `analyst3`,
`admin`) with the password you set as `CRI_SEED_PASSWORD`. On first start the API
migrates the database, registers the bundles and loads 72 synthetic
applications scored by the real models. Set `CRI_SEED_DEMO=0` to start empty.
Without bundles the application starts but cannot score.

Without Docker (PostgreSQL 16 required):

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -e "./ml[train,dev]" -e "./backend[dev]"
export CRI_DATABASE_URL=postgresql+psycopg://USER@localhost:5432/cri
export CRI_BUNDLE_DIR=/path/to/training/run CRI_SEED_PASSWORD=...  CRI_JWT_SECRET=...
cd backend
creditrisk-admin migrate
creditrisk-admin bootstrap --digests "$CRI_BUNDLE_DIR/bundle_digests.json"
creditrisk-admin seed
uvicorn app.main:create_app --factory --port 8000
# in another terminal
cd frontend && npm ci && npm run dev    # http://localhost:5173, proxies /api to :8000
```

Tests:

```bash
(cd ml && pytest)
(cd backend && CRI_TEST_DATABASE_URL=postgresql+psycopg://USER@localhost:5432/cri_test pytest)
(cd frontend && npm run build && npm run lint)
(cd frontend && E2E_PASSWORD=... npx playwright test)   # against a running stack
```

## Model development setup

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
and contract versions. It makes no decision: the risk band and the system's
suggestion come from the versioned risk rules in the backend, and the
recommendation belongs to the analyst.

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
6. **Model bundles are not published.** They were trained on the competition
   dataset, and its redistribution terms have not been verified, so the bundles
   and the data stay out of the repository. To run the application you train
   them yourself (see "Running the pipeline"). The automated tests use small
   models trained on synthetic data.
7. **Demonstration data is synthetic.** The 72 sample applications and their
   credit histories are generated, and details the application form does not
   collect take neutral defaults, so their scores are illustrative.

## License

The code is released under the [MIT License](LICENSE).

The Home Credit Default Risk dataset is not included and is not covered by
this license. It belongs to its provider and is used under the Kaggle
competition rules. Download and use it under those terms.
