# Data architecture

Status: revised 2026-12-11 (ADR-017). Covers how data moves from the source
dataset to features, assessments and analyst reviews, and how correctness is
protected. The offline zones and the feature contract are implemented
(Batch 1); the operational zones are planned for Batch 2.

## 1. Data zones

The Kaggle tables are **analytical source data**. They are not copied into the
operational database.

| Zone | Contents | Store | Lifetime |
|---|---|---|---|
| Z1 Source (offline) | Seven competition CSVs, as downloaded | User's local disk, outside the repository | User-managed; never committed or shipped |
| Z2 Engineered features (offline) | Applicant-grain feature matrix, fingerprinted | Parquet cache in the run's output directory | Regenerable; keyed by data hash and code version |
| Z3 Model artifacts | Model bundles: models, calibrators, bin tables, feature contract, reference distributions, metadata | Bundle store (filesystem volume) | Immutable per version |
| Z4 Operational | Applicants, applications, history snapshots, assessments with feature vectors and model results, recommendations, review events | PostgreSQL | Retention per table ([database-design.md](../database/database-design.md)) |
| Z5 Analytical views | Dashboard and portfolio aggregates | PostgreSQL views | Recomputable from Z4 |

```mermaid
flowchart LR
    Z1[(Z1 source CSVs)] -->|aggregate_* + grain asserts| Z2[(Z2 feature matrix)]
    Z2 -->|train, CV, calibrate| Z3[(Z3 model bundle)]
    intake[Application + history snapshot] -->|validate| Z4a[(Z4 application)]
    Z4a -->|feature builder - same code as training| Z4b[(Z4 feature vector)]
    Z3 --> score[Score + calibrate]
    Z4b --> score --> Z4c[(Z4 model results, explanations)]
    Z4c --> rules[Risk rules] --> Z4d[(Z4 assessment outcome, review)]
    Z4c --> Z5[(Z5 portfolio views)]
    Z4d --> Z5
```

## 2. Serving input contract

The XGBoost model consumes 218 numeric features: 186 raw inputs (104 from the
application record and 82 credit-history aggregates) and 32 derived by the
shared code. The scorecard uses 30 of them. Serving does not receive raw
history tables. It receives two parts:

1. **Application attributes**: the applicant-declared fields from
   `application_train` that the models use (amounts, income, employment,
   family, housing, document flags, region ratings, external scores).
2. **Credit-history snapshot**: the per-applicant aggregates produced by
   today's `aggregate_*` functions (`BURO_*`, `BB_*`, `PREV_*`, `INS_*`,
   `CC_*`, `POS_*`), with an `as_of` timestamp and a source label. In a real
   deployment a bureau and internal-history service would supply this. Here it
   comes from the offline pipeline for imported rows, or is hand-written for
   synthetic applicants.

Business features (`DTI`, `LTI`, `EXT_SOURCE_MEAN`, `HISTORY_SOURCE_COUNT`, …)
are derived from these two parts by **the same function used in training**,
`build_business_features` (non-mutating since Batch 1).

The **feature contract** is a versioned file inside every model bundle:

| Field | Purpose |
|---|---|
| `contract_version` | Semantic version, bumped on any change to names, types, units or derivations |
| `inputs` | Each raw input: name, API alias, type, unit, allowed range, nullable, source part (application or history) |
| `derived` | Each derived feature and the function that produces it |
| `model_features` | Ordered feature list each model expects |
| `excluded` | Features never used as model input (`CODE_GENDER`) |
| `protected_for_reasons` | Attributes never offered as reason codes. In Batch 2 this becomes the explicit eligibility classes (eligible, barred-protected, barred-pending); barred features remain visible in the explanation |

**Implemented in Phase 1 Batch 1** (contract version `1.0.0`,
[model-bundle.md](../ml/model-bundle.md#2-feature-contract)): `inputs` with
name, dtype, nullable, source part and observed training minimum and maximum;
`derived` as a list of names produced by the shared `derive_features`;
`model_features` in order with dtypes; `excluded`; and `rejected_as_leakage`
(`TARGET`). Values outside the observed range are scored and reported per
row, not rejected; a hard allowed range needs domain limits that the dataset
does not document. Not yet implemented: API aliases and units (Batch 2, with
the request models) and `protected_for_reasons` (with reason codes, Batch 2).
Categorical inputs are not model features in `1.0.0`.

Validation order: Pydantic validates the API shape, the contract validates
ranges and types, then the builder runs. (The contract is implemented and
validates in plain pandas inside `creditrisk_ml`; ADR-016.) Unknown fields are rejected, not
ignored. Missing optional inputs become `NaN`, which both models handle
natively. The share of missing inputs is recorded as **data completeness**
and can raise a review flag.

## 3. Training-serving consistency

| Risk | Control |
|---|---|
| Different feature code in training and serving | One package (`creditrisk_ml`) used by both; serving imports the builder, it does not reimplement it |
| Different column order or dtypes | Feature contract fixes order and dtypes; the bundle loader verifies them |
| Library drift changes predictions | Bundle metadata records library versions; loading fails on a mismatch |
| Silent drift between bundle and code | Parity check in every training run: for all holdout rows, prediction through the serving path equals prediction through the training pipeline exactly (scorecard points) or within 1e-9 (PD) |
| Partial inputs behave differently from full inputs | Partial-input behaviour is measured separately (AUC, calibration, change in risk band by missingness pattern), not assumed from native NaN support |

## 4. Point-in-time correctness

**What the dataset allows.** Every history table expresses time relative to
the application date (`DAYS_*`, `MONTHS_BALANCE`), and the snapshot represents
information available at application. There are no absolute dates, so
out-of-time validation is not possible. This is stated beside every reported
metric.

**Controls added in Phase 1:**

- Explicit checks in the offline build (`data.point_in_time_report`, plain
  pandas; ADR-016): history event timestamps relative to application must be
  ≤ 0. The rules per table are listed in `data.POINT_IN_TIME_RULES`; the
  report is written to `point_in_time.json` and the run fails above
  `max_point_in_time_violation_rate` when one is configured. Contractual future dates such as
  `DAYS_CREDIT_ENDDATE` are allowed and documented as known at application.
  Violations are counted and reported, never silently dropped.
- `TARGET` is not referenced during aggregation (already true; covered by a
  test).
- Operational records carry `submitted_at` on the application and `as_of` on
  the history snapshot. Scoring refuses a snapshot whose `as_of` is later than
  the application's `submitted_at`.

## 5. Target leakage controls

Existing and kept:

- Fold-local IV feature selection inside the CV pipeline, with a
  noise-label regression test.
- Calibrators fitted only on out-of-fold training predictions; the frozen
  holdout is read once, after the last fit (tripwire test).
- A high IV triggers provenance review, not automatic removal.

Added:

- The input contract excludes any post-application field. `TARGET` is
  rejected as leakage by the contract, and the operational schema has no
  outcome field at all.

## 6. Lineage

Every prediction can be traced to its inputs and the code that produced it:

```
assessment ─→ feature vector (contract version, feature hash, values)
           ─→ application + history snapshot (as submitted)
           ─→ model results ─→ model_version ─→ bundle (manifest sha256)
                                              ─→ training run (data fingerprint, code commit, split seed, library lock)
           ─→ rule_set version (definition sha256) + rule trace
recommendation ─→ assessment + analyst + system suggestion at that time
```

The data fingerprint is a hash of file names, sizes and content hashes of the
source CSVs, recorded in the bundle and the feature cache key.

## 7. Data quality

| Check | Where | Action on failure |
|---|---|---|
| Schema, types, ranges of source tables | Offline build (planned; the serving contract is enforced in Batch 1, source tables are not yet) | Fail the run |
| Grain: one row per applicant after every join | Offline build (existing asserts) | Fail the run |
| Point-in-time check | Offline build | Report counts; fail above a threshold set in config |
| Request shape and contract ranges | API | 422 with field-level errors |
| Sentinel values (`DAYS_EMPLOYED = 365243`) | Shared builder | Mapped to NaN plus flag, as today |

## 8. Assessment and review history

Assessments (with their model results and feature vectors), recommendations
and review events are **insert-only**. Corrections create new records that
reference the old ones. This keeps history trustworthy: re-running the risk
rules on a stored assessment's inputs and rule-set version must reproduce the
stored band, flags and suggestion. A mismatch is reported, not overwritten
(a test, not an endpoint; replay endpoints are deferred).

## 9. Outcomes (delayed labels): deferred

Default outcomes arrive long after scoring in a real lender. The application
does not record them: monitoring and delayed-label performance are deferred
([scope-and-roadmap.md](../product/scope-and-roadmap.md#deferred-work)). If
they are added later, outcomes would be filled from the frozen holdout's
labels for imported rows and labelled a **simulated outcome feed** wherever
shown.
