# Current-state assessment

Status: Phase 0 audit of the offline modelling pipeline in `ml/`, the
baseline that CreditRisk Intelligence evolves from. It is a **historical
snapshot** and describes the code as audited, before Phase 1 Batch 1. The
status table at the end of section 3 records what Batch 1 changed. For the
current plan see [scope-and-roadmap.md](../product/scope-and-roadmap.md); the
disposition column below was written for the Phase 0 platform design and is
read here in the product-first direction (ADR-017).

## 1. What exists today

An offline, batch-oriented credit risk modelling pipeline for the Home Credit
Default Risk dataset. It runs from a CLI (`ml/credit_risk_model.py`). There is
no service, API, database or user interface yet.

| Area | What exists |
|---|---|
| Entry point | `ml/credit_risk_model.py`: CLI, orchestration (`run_pipeline`), artifact writing, reason codes |
| Data layer | `ml/src/data.py`: chunked CSV reads with a memory ceiling, six one-to-many aggregations to applicant grain, grain assertions after every join, parquet feature cache, `PipelineConfig` |
| Features | `ml/src/features.py`: 38 business-rationale features with a plain-language glossary, `DAYS_EMPLOYED` sentinel handling, population segments, excluded-feature list (`CODE_GENDER`) |
| Scorecard | `ml/src/woe.py`: monotonic WOE binning, fold-local IV selection (`IVSelector`), points scaling (base 600, PDO 20), per-applicant points breakdown |
| Challenger | `ml/src/models.py`: XGBoost builder with constrained capacity, repeated stratified CV with out-of-fold scores, native tree contributions, optional SHAP |
| Calibration | `ml/src/calibration.py`: Platt and isotonic calibrators, nested cross-fitting for method selection, holdout metrics with paired bootstrap, reliability and segment calibration |
| Decision analytics | `ml/src/evaluation.py`: bootstrap AUC CI, PSI, segment performance, model agreement, capacity analysis, threshold economics, business-impact simulation with explicit assumptions |
| Tests | 93 pytest tests on synthetic data (no Kaggle data needed): WOE, scorecard parity, CV protocol leakage, calibration controls, evaluation invariants, dependency pins, artifact completeness |
| CI | GitHub Actions: ruff and pytest on Python 3.11 for pushes and PRs to `main` |
| Reproducibility records | `docs/ml/reproducibility/`: baseline reproduction, frozen-split protocol, calibration protocol and results |

### Verified during this audit

- `pytest`: 93 passed. `ruff check`: clean. Run on 2026-12-10 with Python 3.11
  and the pinned packages (numpy 1.26.4, pandas 2.2.2, scikit-learn 1.9.1,
  xgboost 2.1.4).
- The full training pipeline was **not** re-run. Model metrics below are quoted
  from the committed reproducibility records, not re-measured.

### Results of record (quoted, not re-measured)

From [`step1a-protocol.md`](../ml/reproducibility/step1a-protocol.md) and [`step1b-results.md`](../ml/reproducibility/step1b-results.md)
(frozen holdout, split seed 20261017, 61,503 rows, default rate 8.07%):

| Model | CV AUC | Holdout AUC | Calibrated holdout ECE | Calibration method |
|---|---|---|---|---|
| Scorecard (WOE + logistic, 30 features) | 0.7506 ± 0.0057 | 0.7490 | 0.0037 | Platt |
| XGBoost (218 features) | 0.7825 ± 0.0051 | 0.7799 | 0.0027 | Platt |

Earlier figures from a seed-42 split (0.7516 / 0.7848) are superseded by the
numbers above.

## 2. Component inventory and disposition

| Component | Disposition | Reason |
|---|---|---|
| Scorecard as interpretable champion baseline, XGBoost as nonlinear challenger | **Preserve** | Owner decision (ADR-004); final selection after reproducible evaluation |
| History aggregations (`aggregate_*`), grain asserts | **Preserve** | Correct, memory-safe, tested. Becomes the offline feature build |
| `fix_days_employed`, `build_business_features`, glossary | **Preserve, refactor** | Must become the single feature function shared by training and serving; it currently mutates its input |
| `WOETransformer`, `IVSelector`, scorecard points | **Preserve** | Core scorecard, explainability and reason-code source |
| `scorecard_total_points` / `scorecard_applicant_points` parity | **Preserve** | Already the serving-grade points function (parity test exists) |
| XGBoost builder, repeated CV, OOF scores | **Preserve** | Challenger and calibration input |
| `boosting_contributions` (native `pred_contribs`) | **Preserve** | Serving-time explanation without the `shap` dependency |
| `ml/src/calibration.py` | **Preserve** | Protocol is sound and documented; calibrators become part of the model bundle |
| `compare_model_agreement`, `capacity_analysis` | **Preserve, re-home** | Agreement logic informs the risk rules' "assessments differ" flag; capacity analysis stays as offline evidence that PD ordering helps prioritisation |
| `population_stability_index`, `bootstrap_auc_ci`, `segment_performance` | **Preserve** | Offline evaluation; reuse for monitoring is deferred |
| `business_impact_simulation`, `BusinessAssumptions` | **Preserve as analysis** | Offline scenario analysis in neutral currency units; every value is a labelled, illustrative assumption |
| `run_pipeline` orchestrator | **Refactor** | One long function mixes training, evaluation, reporting and an example explanation; it has to export a model bundle |
| Deterministic reason codes | **Preserve, extend** | Needs the shared protected-attribute exclusion and stable reason-code identifiers |
| LLM-based reason-code wording | **Removed** | Not part of this repository (ADR-008). Reason codes are deterministic |
| Walkthrough notebook | **New (planned)** | A neutral walkthrough regenerated from the run of record |
| Model persistence | **New** | Only calibrators are saved (`calibrators.joblib`); base models, bin tables and the feature contract are not persisted, so nothing can be served |
| Service, API, database, UI, auth, review history | **New** | Not present; planned in Batches 2–4. Monitoring is deferred |

## 3. Technical debt

Ordered by impact on the platform work.

1. **No inference artifact.** Fitted base models are not saved. A versioned
   model bundle (model, calibrator, bin tables, feature contract, reference
   distributions, metadata) is a prerequisite for any serving.
2. **Not an installable package.** `ml/src/` is imported by path, and the
   pipeline, SHAP and plotting dependencies share one requirements file.
   Training and serving need separate dependency sets.
3. **Feature function mutates its input** (`build_business_features`).
   Unsafe once the same function serves API requests.
4. **Feature cache key** (`features_full.parquet`) ignores data source and
   code version; a stale cache can be reused silently.
5. **Point-in-time guards are implicit.** The aggregations rely on the
   dataset's construction (history expressed relative to the application
   date). There is no explicit check that history rows precede the
   application. The data has no absolute dates, so out-of-time validation is
   not possible.
6. **PSI is computed train (in-sample) vs holdout**, which mixes overfitting
   with population shift. Monitoring should use out-of-fold or holdout
   reference distributions.
7. **Broad exception handling**: two `except BaseException` blocks in the
   orchestrator.
8. **Global warning suppression** at import time (`warnings.filterwarnings`)
   and in `pytest.ini`.
9. **Categorical features are unused** (numeric-only model inputs).
10. **Plain-text logging**; no structured logs or request correlation.
11. **CI** covers lint and tests on one Python version; no type checking,
    no dependency audit, no coverage threshold.
12. **Scorecard segment calibration**: 7 of 19 segments flagged on the
    holdout (`step1b-results.md`). A model-quality issue, not a code defect,
    and relevant to which model drives decisions.
13. **Generic package name.** The ML package is named `src`; renaming it is
    part of ADR-002.

**Status after Phase 1 Batch 1.** The list above is the audit as written.
Changes since:

| Item | Status |
|---|---|
| 1 No inference artifact | Resolved: versioned JSON-only bundles with a verified loader ([model-bundle.md](../ml/model-bundle.md)) |
| 2 Not an installable package | Resolved: `ml/src/creditrisk_ml`, dependencies split into core, `train` and `dev` extras |
| 3 Feature function mutates its input | Resolved (test) |
| 4 Feature cache key | Resolved: a sidecar key with data fingerprint, feature-definitions version, package version, sample and seed; a mismatching cache is rebuilt |
| 5 Point-in-time guards implicit | Resolved for what the data allows: explicit per-table scan, counts recorded in `point_in_time.json`, optional failure threshold. Out-of-time validation is still impossible |
| 6 PSI in-sample vs holdout | Partly: bundles store holdout PD quantiles as the monitoring reference. The train-vs-holdout PSI line in the training log is kept as a diagnostic so the methodology output is unchanged |
| 7 `except BaseException` | Resolved (`except Exception`) |
| 8 Global warning suppression | Resolved at import time (filters only inside the CLI); `pytest.ini`: see the testing strategy |
| 9 Categorical features unused | Open (deferred) |
| 10 Plain-text logging | Open (Batch 2, with the API) |
| 11 CI | Partly: coverage report added; type checking and dependency audit open |
| 12 Scorecard segment calibration | Open (model quality, not code) |
| 13 Generic package name | Resolved |

New, found during Batch 1: `--keep-gender` has no effect, because
`CODE_GENDER` is a string column and model inputs are numeric only. The flag
is kept for compatibility and documented; fixing it belongs with categorical
features.

## 4. Constraints inherited from the data

- Outcomes exist only for historically approved loans: no reject inference.
- No absolute dates: validation is a stratified random split with a frozen
  holdout, not out-of-time.
- Loan amounts have no stated currency.
- The dataset is governed by Kaggle competition rules. Raw rows are not
  redistributed in this repository, its images, or its demos.
