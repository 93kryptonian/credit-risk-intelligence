# Model bundle, scoring contract and serving parity

Status: implemented in Phase 1 Batch 1 (`ml/src/creditrisk_ml/`). Library
only: there is no HTTP API, model reference table or risk-rules module yet
(planned for Batch 2; see [scope-and-roadmap.md](../product/scope-and-roadmap.md)).

## 1. Package layout

```
ml/
├── pyproject.toml            # installable package `creditrisk-ml`, exact pins
├── src/creditrisk_ml/
│   ├── config.py             # seeds, IV selection, PipelineConfig (no side effects)
│   ├── data.py               # CSV I/O, history aggregation, data fingerprint,
│   │                         # point-in-time scan, keyed feature cache
│   ├── features.py           # business features, derived-feature list, derive_features()
│   ├── woe.py  models.py  calibration.py  evaluation.py   # methodology of record
│   ├── contract.py           # FeatureContract: inputs, order, dtypes, validation
│   ├── bundle.py             # export, integrity verification, loading
│   ├── inference.py          # PDScorer, ScoreResult
│   ├── training.py           # run_training(): the training workflow
│   ├── cli.py                # `creditrisk-train`
│   └── exceptions.py
└── tests/
```

Public interface (`creditrisk_ml.__all__`): `load_bundle`, `ModelBundle`,
`PDScorer`, `ScoreResult`, `FeatureContract`, `PipelineConfig` and the
exception classes.

```python
from creditrisk_ml import load_bundle, PDScorer

bundle = load_bundle(path, expected_manifest_sha256)
scorer = PDScorer(bundle)
results = scorer.score(frame)        # batch; one ScoreResult per row, input order
result = scorer.score_one(record)    # a batch of one: same code path
```

## 2. Feature contract

Built from the training frame (`contract_from_training`) and shipped in every
bundle as `feature_contract.json` (contract version `1.0.0`, feature
definitions version `1.0.0`).

| Field | Content |
|---|---|
| `inputs` | Every raw numeric input: application attributes and the credit-history snapshot (`BURO_*`, `BB_*`, `PREV_*`, `INS_*`, `CC_*`, `POS_*`). Name, dtype, nullable, source, observed training min and max |
| `derived` | The 32 columns recomputed from the inputs (`DAYS_EMPLOYED_ANOM` and the business features) |
| `model_features` | Ordered list of model columns with dtypes; the order of the training matrix |
| `excluded` | `CODE_GENDER` |
| `rejected_as_leakage` | `TARGET` |

Rules:

- Dtypes are those the training transformations received, because integer and
  float inputs promote differently in the derived arithmetic. `DAYS_EMPLOYED`
  is the raw `int32` value, including the `365243` sentinel; the shared
  derivation applies the sentinel fix.
- A field is nullable when the training data had missing values for it.
  Integer fields are never nullable.
- Validation rejects, listing every problem at once: missing fields, unknown
  fields, `TARGET` (reported as leakage), nulls in non-nullable fields,
  non-numeric values, booleans, infinities, fractional or out-of-range
  integers.
- Values outside the observed training range are scored and reported per row
  in `out_of_range_features`. They are not errors.
- `input_completeness` is the share of inputs with a value.
- Categorical fields are not model inputs in contract 1.0.0. There are no
  category encodings and so no unseen categories. Categorical features are an
  deferred experiment ([modeling-strategy.md](modeling-strategy.md) section 3).

## 3. Shared feature derivation

Training builds the matrix with `fix_days_employed` (before the history
joins), `build_business_features` and `downcast_frame`. Serving calls the same
three functions through `features.derive_features` on the validated input,
then selects and casts the contract's model features. `build_business_features`
no longer mutates its input.

A test rebuilds the full training matrix from the raw inputs through the
serving path and requires exact equality of values, missing positions and
dtypes. Another requires single-row derivation to equal batch derivation.

## 4. Bundle format (format version 1)

```
<output>/bundles/<model_id>/<model_version>/
  manifest.json              format_version, model_id, model_version, files[path, bytes, sha256]
  metadata.json
  feature_contract.json
  model/scorecard.json       scorecard: per feature edges, WOE, integer points, missing bin; coefficients, base score
  model/xgboost.json         XGBoost: native JSON model
  calibration/calibrator.json   method, risk input, parameters (Platt: mean, std, coef, intercept; isotonic: thresholds)
  scorecard_points.csv       scorecard only: the published points table
```

- One bundle per model version. The scorecard (`scorecard-calibrated`) and
  XGBoost (`xgb-calibrated`) are separate bundles. Neither is designated
  champion by the bundle; the role is set later, as a model reference record.
- Bundles are immutable: export refuses an existing directory.
- **No pickled artifacts.** The scorecard is fully described by its bins,
  WOE values, integer points and coefficients; XGBoost has a native JSON
  format; both calibrators are a handful of numbers. Loading a bundle parses
  JSON only and never executes stored code. (This replaces the joblib plan in
  the Phase 0 design; see ADR-015.)
- `metadata.json` holds:
  - model id, version and family
  - training timestamp and code version (git commit, uncommitted-changes flag)
  - feature contract version and bundle format version
  - training data reference (data fingerprint: name, size and SHA-256 of
    each source CSV; split seed and method; row counts)
  - training configuration (seeds, CV design, IV selection, estimator
    parameters, scorecard scaling)
  - calibration (method, selection rule result, what it was fitted on)
  - Python and library versions
  - metrics, kept apart by kind:
    - `discrimination_raw_model`: CV AUC; holdout AUC with its CI; PR-AUC
    - `calibrated_probability_quality`: Brier, log loss, ECE, calibration
      intercept and slope, mean PD, each with paired-bootstrap intervals
    - `uncalibrated_probability_quality`
    - `calibration_flags`
    - `ranking_at_review_capacity`: precision@K, recall@K and lift at
      5–30% capacity
    - `reference`: holdout PD quantiles for later monitoring

## 5. Integrity verification

`load_bundle(path, expected_manifest_sha256)` performs, in order:

1. Refuse a missing directory or a malformed expected digest.
2. Hash `manifest.json` and compare it with the expected digest
   (constant-time compare).
3. Check the manifest structure and format version (only `1` is supported).
4. Validate every listed path: relative, normalised, no `..`, no absolute
   paths, no backslashes, no symbolic links anywhere in the bundle.
5. Every file in the directory must be listed, and every listed file must
   exist with the recorded size and SHA-256.
6. Parse metadata, contract, calibrator and model, from the same bytes that
   were hashed (no second read between check and use). Validate identity
   (manifest and metadata agree), version formats, family, contract
   consistency, and that the calibrator's risk input fits the model family.
7. Compare Python minor version and the `numpy`, `pandas` and `xgboost`
   versions with the recorded ones. A mismatch is refused
   (`EnvironmentMismatchError`). `check_runtime=False` exists for inspection
   only.

### Threat model

| Threat | Covered | How |
|---|---|---|
| Accidental corruption, partial copy, stale file | Yes | Per-file SHA-256 and size; every file listed |
| A file changed without updating the manifest | Yes | Per-file hash |
| Bundle and manifest rewritten consistently | Yes, **if** the expected digest is stored separately | Manifest digest checked against the caller's trusted value |
| Extra files dropped into the bundle (for example a pickle) | Yes | Unlisted files are refused; nothing is unpickled anyway |
| Path traversal or symbolic links pointing outside the bundle | Yes | Path validation; links refused |
| Code execution on load | Mitigated by design | JSON only; no pickle or joblib |
| Library drift changing predictions | Yes | Version check on load |
| An attacker who can change both the bundle and the stored trusted digest | **No** | Needs a separate trust anchor (a reference store with restricted write access, signed releases). Out of scope |
| Malicious but well-formed model parameters signed off by the trust anchor | **No** | Review of a bundle before an administrator registers it, not integrity. Approval workflows are deferred |
| Denial of service through very large files | Partly | Bundles are read whole into memory; no size limit is enforced yet |

Where the trusted digest lives: a training run writes `bundle_digests.json`
next to the bundles. That file is a record of the run, not a trust anchor:
anyone who can rewrite the bundles can rewrite it. In Batch 2 the digest moves
to the `model_versions` table, written once at registration. Until then the
digest is supplied by whoever deploys the bundle.

## 6. PD scoring contract

`PDScorer.score(frame, request_ids=None) -> list[ScoreResult]`:

1. Validate the input against the contract. Any error raises
   `InputValidationError` with every problem listed; nothing is partially
   scored.
2. Derive features with the shared functions, then select and cast model
   features in contract order.
3. Compute the raw model output: the integer scorecard points, or the
   uncalibrated XGBoost probability.
4. Calibrate: the scorecard uses `-points`, XGBoost uses `logit(p)`; the
   result is clipped to `[1e-4, 1 - 1e-4]`, as in training. A non-finite PD
   or a PD outside `[0, 1]` raises `ScoringError`.

`ScoreResult` fields:

- `request_id`: defaults to the index label
- `pd`
- `raw_score`
- `model_id`, `model_version`, `model_family`
- `feature_contract_version`
- `bundle_manifest_sha256`
- `scored_at`: UTC, one timestamp per call
- `input_completeness`
- `out_of_range_features`

Ordering follows the input. `score_one` is a batch of one, and `score_frame`
returns the same results as a DataFrame.

The result carries a probability only: no approval, decline, referral, risk
band, limit or review assignment. Risk bands, review flags and the system
suggestion belong to the risk rules, and the recommendation belongs to the
analyst ([risk-rules-and-review.md](../architecture/risk-rules-and-review.md);
Batch 2). Explanations (points breakdown, reason codes, SHAP values) are also
Batch 2: they will be computed from a loaded bundle through a separate
interface that leaves this scoring contract unchanged
([modeling-strategy.md](modeling-strategy.md#9-explainability)).

## 7. Training-serving parity

Every training run checks parity on **all** frozen-holdout rows after
exporting the bundles (`serving_parity.json`):

- **Input.** The raw holdout inputs: contract input columns, with
  `DAYS_EMPLOYED` restored to its raw value.
- **Serving path.** `load_bundle`, then validation, shared derivation, the
  JSON-loaded model and the JSON-loaded calibrator.
- **Training path.** The in-memory fitted pipeline or classifier and the
  calibrator from the calibration stage; these are the holdout PDs the
  calibration metrics are computed on.
- **Feature matrix.** The rebuilt matrix must equal the training matrix:
  values, missing positions, dtypes and column order.
- **Scorecard.** Integer points must be identical (tolerance 0).
- **PD.** Absolute difference at most `1e-9` for both models.
- **XGBoost raw probability.** Also within `1e-9`.

The expected difference is exactly zero: both paths run the same arithmetic
on the same values, and the model files round-trip exactly. The tolerance
only absorbs platform summation-order effects. The CLI exits with status 2
if parity fails.

## 8. Known limitations

- The serving input is the pre-aggregated history snapshot (ADR-009). Parity
  therefore covers everything after aggregation. The aggregation itself is
  shared code but runs only offline.
- `bundle_digests.json` is not a trust anchor (section 5).
- No bundle size limit, no signing.
- A training run still writes `calibrators.joblib` to its output directory,
  as before Batch 1. It is a legacy training artifact kept for the existing
  reports; it is not part of any bundle, and nothing in the serving path
  (`bundle`, `inference`, `contract`) imports joblib or pickle.
- Library versions must match exactly. Upgrading xgboost, numpy or pandas
  means a new bundle.

## 9. Explanations and reason codes (as built)

- `explain.py`: `explain(bundle, inputs)` returns every factor with its amount.
  Scorecard amounts are points compared with the median factor points of the
  same applicant; baseline plus amounts reproduce the integer score exactly.
  XGBoost amounts are exact tree contributions in log-odds of the uncalibrated
  output; reconstruction is within 1e-3 (measured about 2.5e-6). Calibration is
  never part of an explanation.
- `reasons.py`: a versioned catalogue (R01–R11) and a feature classification
  (`eligible`, `barred_protected`, `barred_pending`; an unlisted feature is
  barred-pending). Reason codes come from the scorecard only, are netted per
  code, and are limited to four. Barred factors stay in the full explanation with
  `reason_eligible: false`.
- `labels.py`: plain-language labels and value kinds for display.
- `ScorecardRuntime.feature_points` and `PDScorer.score_matrix` were added;
  scoring results are unchanged and all Batch 1 tests pass unmodified.

Barring a factor from reason codes does not remove its influence on the
estimate; the scorecard uses age and age-derived inputs.
