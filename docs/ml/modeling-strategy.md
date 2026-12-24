# Modelling strategy and governance

Status: revised 2026-12-11 (ADR-017). Implemented (Batch 1): training, CV,
calibration, bundle export, verified loading and PD scoring. Planned
(Batch 2): explanations and reason codes, model references in the database,
and use by the application. Deferred: monitoring, retraining triggers,
promotion governance. Metrics are quoted from
[`reproducibility/`](reproducibility/); none were re-measured for this
document.

## 1. Models and their jobs

| Model | Role | Why |
|---|---|---|
| WOE + logistic scorecard, 30 features, Platt-calibrated | **Interpretable baseline and champion candidate** | Points that add up by hand; one model drives the PD and supplies the reason codes; established, validated scorecard methodology. Holdout AUC 0.7490; 7 of 19 segments flagged for calibration gaps |
| XGBoost, 218 features, Platt-calibrated | **Nonlinear challenger** | Higher discrimination (holdout AUC 0.7799); 0 of 10 PD deciles and 1 of 19 segments flagged. Scored in shadow mode; evidence for disagreement referrals and for the next selection decision |
| LightGBM | **Optional challenger, evidence-dependent** | Evaluated only if the XGBoost challenger leaves a measurable question open. Adopted only on evidence from the same protocol |

**Final model selection happens after reproducible evaluation.** The scorecard
holds the champion role for the initial platform. Whether it keeps that role,
or a challenger replaces it, is decided by the promotion gate in section 5,
run on a reproducible training run. It is not decided by the figures quoted
here.

The models output **calibrated PD**. They do not output decisions. Bands,
thresholds and review flags belong to a versioned rule set
([risk-rules-and-review.md](../architecture/risk-rules-and-review.md)), and
the recommendation belongs to the analyst. In the analyst interface the
champion is the *primary assessment* and the challenger the *second opinion*
([ux-requirements.md](../product/ux-requirements.md#2-terminology)).

## 2. Pipeline

```mermaid
flowchart TB
    src[(Source CSVs<br/>local, user-downloaded)] --> agg[Aggregate history to applicant grain<br/>grain asserts, point-in-time scan]
    agg --> fb[Feature builder<br/>shared with serving]
    fb --> cache[(Feature cache<br/>keyed by data + code fingerprint)]
    cache --> split[Frozen split<br/>seed 20261017, 80/20 stratified]
    split --> cv[Repeated stratified CV 5x2<br/>fold-local IV selection]
    cv --> oof[OOF scores<br/>averaged per applicant]
    oof --> nested[Nested cross-fitting<br/>choose Platt vs isotonic]
    nested --> calfit[Fit final calibrators on OOF]
    split --> final[Fit final models on train partition]
    final --> hold[Evaluate once on frozen holdout<br/>discrimination, calibration, capacity, segments]
    calfit --> hold
    hold --> bundle[Export model bundle<br/>models, calibrators, bin tables, feature contract,<br/>reference quantiles, metadata, sha256]
    bundle --> reg[Record as a model version<br/>trusted digest stored - Batch 2]
    reg --> use[Administrator sets champion or challenger<br/>used by the application - Batch 2]
```

Everything up to "Evaluate once on frozen holdout", plus bundle export, is
implemented in `ml/src/creditrisk_ml` (`training.run_training`, CLI
`creditrisk-train`). Recording a model version and choosing its role are
Batch 2, as database records and an administrator action, without an approval
workflow.

## 3. Feature engineering

- History aggregations and 38 business features as today, with the
  non-mutating refactor and the feature contract
  ([data-architecture.md](../architecture/data-architecture.md)).
- **Categorical features (deferred experiment):** XGBoost native categoricals and
  one-bin-per-category WOE for the scorecard, with rare categories merged.
  Kept only if CV AUC does not drop and calibration is no worse; the measured
  effect is reported either way. A kept change means a new contract version
  and a new model version.
- Gender stays excluded from model inputs. **Existing features are not removed
  without retraining and evaluation** (decision D3). The scorecard of record
  uses age and age-derived features (`AGE_YEARS`, `DAYS_BIRTH`,
  `EMPLOYED_RATIO`) and a region rating. These are kept in the model and
  excluded from reason codes, while their contribution stays visible in the
  explanation. This is a documented model limitation, not a fix. Whether to
  retrain without them is a model-improvement decision for later, to be taken
  with measured effects on discrimination and calibration.
- The scorecard keeps its existing baseline methodology (points against the
  median of each feature's bin points) for the Batch 2 explanations.

## 4. Calibration

The protocol in `step1b-calibration-protocol.md` stays authoritative: nested
cross-fitting chooses the method on training rows only, final calibrators are
fitted on averaged OOF scores, and the frozen holdout is evaluated once.
Calibrators ship inside the bundle with the model they belong to. A
calibrator is never reused across model versions.

Stated beside every PD: calibrated on historically approved loans, so it says
nothing reliable about rejected applicants, applicants unlike that population,
or incomplete records.

## 5. Model selection and champion–challenger

**Offline selection** (new candidate vs current champion) uses the same frozen
holdout and protocol. A candidate is eligible to replace the champion only if
all of the following hold. The four-batch plan keeps the scorecard as
champion, so this gate is a standing rule for a later model change, not a
scheduled workflow:

1. Holdout AUC is not lower than the champion's beyond the paired-bootstrap
   interval of the difference.
2. Calibration: ECE ≤ 0.01, |relative mean-PD gap| ≤ 5%, and no more
   decile flags than the champion.
3. Capacity metrics at a stated review capacity (precision@K, recall@K, lift)
   are not worse beyond their intervals.
4. The fairness audit (deferred) has been run and its findings written up.
5. Serving-parity and bundle-integrity tests pass.

These are proposed defaults, to be confirmed at the first model change.

**In the application** (Batch 2):

- The **champion** (initially the scorecard) provides the estimate, the risk
  band, the key risk factors and the credit score.
- The **challenger** (XGBoost) is scored on every application and stored as
  the *second opinion*. It never sets the suggestion. When the two assessments
  fall at least two risk bands apart, a review flag tells the analyst to look
  closer. Existing analysis shows the cell flagged only by XGBoost defaults at
  2.3× the base rate (seed-42 split), so the flag is expected to matter. Its
  effect is measured, not assumed.
- Because the flag only sends attention to a human, the challenger can add
  scrutiny but can never produce an outcome.

Repeated holdout use for successive candidates erodes its independence. Each
use is logged, and a candidate's report states how many prior model
selections used the same holdout.

## 6. Model bundle and model references

**Bundle** (one directory per model version, immutable; implemented in
Phase 1 Batch 1, format version 1; full specification in
[model-bundle.md](model-bundle.md)):

| Item | Content |
|---|---|
| `manifest.json` | Format version, model id and version, size and sha256 of every other file |
| `model/scorecard.json` or `model/xgboost.json` | Scorecard: bins, WOE, integer points, coefficients. XGBoost: native JSON model. One bundle per model version; champion and challenger are separate bundles |
| `calibration/calibrator.json` | Chosen method, risk input and fitted parameters |
| `scorecard_points.csv` | Scorecard only: the published, hand-checkable points table |
| `feature_contract.json` | See data architecture |
| `metadata.json` | Data fingerprint, code commit, split seed, configuration, library versions, created time; metrics by kind (raw discrimination, calibrated and uncalibrated probability quality, calibration flags, capacity metrics); holdout PD quantiles as the monitoring reference |

Changes from the Phase 0 plan: no joblib or pickle (ADR-015), and the planned
`reference.json` and `metrics.json` are sections of `metadata.json`.
Per-feature reference distributions for PSI are not stored yet; they come
with monitoring (deferred).

The loader requires the sha256 of `manifest.json` from outside the bundle,
verifies every file before parsing anything, and refuses unlisted files,
unsafe paths and library-version mismatches.

**Model references (Batch 2):** a `model_versions` table holds the bundle path
and the manifest hash (the trusted digest), contract version, the offline
metrics summary and the role (champion, challenger or retired). An
administrator registers a bundle and sets its role; there is no approval
workflow. The table is the serving source of truth. MLflow is not planned; if
retraining ever becomes regular it can be added for experiment tracking, with
the table still authoritative for serving
([decisions.md](../architecture/decisions.md)).

## 7. Decision: the scorecard is the initial champion

Decided by the project owner (ADR-004). The scorecard is the interpretable
champion baseline and XGBoost the nonlinear challenger.

| Consequence | How it is handled |
|---|---|
| The model that sets the PD also supplies the reason codes | Reason codes and PD stay consistent; no cross-model explanation caveat |
| Lower discrimination than XGBoost on the holdout (0.7490 vs 0.7799) | The second opinion and the "assessments differ" review flag route attention to cases XGBoost rates riskier; the effect is measured, not assumed |
| 7 of 19 segments flagged for calibration gaps, including thin-file applicants | Shown in the model information area. Thin-file and low-completeness applications raise review flags in the default rule set. Recalibration or segment terms are candidates for the next model version |
| Replacing the champion | Only through the section 5 gate on a reproducible run, with the explainability consequences documented |

## 8. Inference

- The backend loads the champion and challenger bundles through the model
  references in the database (verifying the trusted digest and library
  versions) and keeps them in memory. For each application it validates the
  input, derives features with the shared code, scores both models, calibrates,
  explains. Pure CPU, no network calls.
- One request assesses one application. Single and batch scoring in the ML
  package share one code path; a batch scoring service and worker are deferred.
- Inference does not use `predict()`. Ranking and rules use the calibrated PD,
  never a 0.5 threshold.

## 9. Explainability

Planned for Batch 2; interface in
[low-level-design.md](../architecture/low-level-design.md#planned-explanation-interface-batch-2-in-creditrisk_ml).
Explanations describe how the model produced its output. They are not causal
explanations of anything in the applicant's life.

| Output | Source | Output space and unit | Label shown to analysts |
|---|---|---|---|
| Scorecard contributions and total score | WOE bin table of the scorecard (validated methodology: monotonic bins, PDO scaling, points parity test) | Integer score; points against a typical applicant | Credit score and points; adds up to the total exactly |
| Reason codes | Scorecard factors with the largest shortfall against a typical applicant, mapped through a versioned catalog and an eligibility list | Same as above | Key risk factors: stable code plus fixed plain-language text; protected attributes excluded |
| XGBoost challenger contributions | Tree SHAP from the loaded booster (XGBoost's native contributions; the `shap` library stays offline for global analysis) | The raw model output before calibration, in log-odds | Second-opinion factors that raise and lower the estimate; not the calibrated PD |

Rules that apply to every explanation:

- The explanation says what it explains, its unit, its baseline and how the
  contributions relate to the output. Contributions and baseline reconstruct
  the explained output within a stated tolerance, and a test enforces it on a
  real bundle.
- **Calibration is not part of the explanation.** The calibrators are
  nonlinear, so contributions do not add up to the calibrated PD, and nothing
  is presented as if they did. The PD is shown next to the explanation, not
  derived from it.
- Direction is normalised for consumers: `raises_risk` or `lowers_risk`. For
  the scorecard, higher points lower the estimated risk; for XGBoost, positive
  log-odds raise it.
- **Reason-code mapping is validated**, not free-form. A versioned catalog maps
  features to codes and fixed neutral text. Tests check that every selectable
  feature has a mapping, that no barred attribute (nor any alias or derived
  feature of one) can be selected and an unclassified feature defaults to
  barred, and that codes for a given input are
  deterministic. Selection depends only on the record's own contributions,
  never on global importance, correlation or free text.
- SHAP explains the tree model. It is not the source of reason codes while the
  scorecard is champion.
- The scorecard of record uses age twice (`AGE_YEARS`, `DAYS_BIRTH`), an
  age-derived ratio (`EMPLOYED_RATIO`) and a region rating. These contribute
  to the score and stay visible in the explanation; the eligibility classes
  bar them from reason codes (decision D3), and that does not remove their
  influence from the model ([product-requirements.md](../product/product-requirements.md#6-protected-attributes-and-explanation-eligibility)).

No language model generates, selects or rewords reason codes or any other
explanation in the application.

## 10. Monitoring and retraining (deferred)

Not planned for the four batches. The project has a static public dataset and
no live traffic, so there is no drift to observe, and any demonstration would
use labelled synthetic shifts, never presented as observed drift. What
exists: each bundle stores its holdout metrics and reference PD quantiles, so
monitoring can be added later. The design for it is kept in
[evaluation-strategy.md](evaluation-strategy.md#5-online-monitoring-metrics-deferred).

If monitoring is ever added, retraining stays **trigger-based and
human-approved**, never automatic: a score or feature PSI of 0.25 or more, a
delayed-label calibration flag (relative mean-PD gap above 5% or ECE above
0.01), an AUC drop beyond the reference interval, or a new data or feature
contract would each start an investigation and, if confirmed, a new candidate
version through the section 5 gate.

## 11. Governance

- Each model version has a model card, shown in the model information area,
  generated from the bundle's `metadata.json`: purpose, data, exclusions,
  method, offline metrics with intervals, calibration flags, limitations. The
  metrics are labelled as offline holdout evaluation.
- An administrator records a bundle as a model version and sets its role. The
  loader verifies the trusted digest, so a replaced bundle is refused.
  Promotion approvals by a second person are deferred.
- A rule set records the PD contract it expects; a model whose output contract
  differs is refused for it.
