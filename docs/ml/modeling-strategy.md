# Modelling strategy and governance

Status: Phase 0 design. The training, CV and calibration stages exist today.
Bundle export, registry, serving and monitoring are planned. Metrics are
quoted from [`reproducibility/`](reproducibility/); none were re-measured for this document.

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

The models output **calibrated PD**. They do not output decisions.
Thresholds, bands and capacity belong to the decision policy
([decision-engine.md](../architecture/decision-engine.md)).

## 2. Pipeline

```mermaid
flowchart TB
    src[(Source CSVs<br/>local, user-downloaded)] --> validate[Validate source schema<br/>Pandera]
    validate --> agg[Aggregate history to applicant grain<br/>grain asserts, point-in-time checks]
    agg --> fb[Feature builder<br/>shared with serving]
    fb --> cache[(Feature cache<br/>keyed by data + code fingerprint)]
    cache --> split[Frozen split<br/>seed 20261017, 80/20 stratified]
    split --> cv[Repeated stratified CV 5x2<br/>fold-local IV selection]
    cv --> oof[OOF scores<br/>averaged per applicant]
    oof --> nested[Nested cross-fitting<br/>choose Platt vs isotonic]
    nested --> calfit[Fit final calibrators on OOF]
    split --> final[Fit final models on train partition]
    final --> hold[Evaluate once on frozen holdout<br/>discrimination, calibration, capacity, segments, fairness]
    calfit --> hold
    hold --> bundle[Export model bundle<br/>models, calibrators, bin tables, feature contract,<br/>reference distributions, metadata, sha256]
    bundle --> reg[Register model version<br/>candidate]
    reg --> review{Governance review}
    review -->|approved| promo[Challenger or champion]
    review -->|rejected| retired[Retired with reason]
```

Everything up to "Evaluate once on frozen holdout", plus bundle export, is
implemented in `ml/src/creditrisk_ml` (`training.run_training`, CLI
`creditrisk-train`). Registration and promotion are new (Batch 2).

## 3. Feature engineering

- History aggregations and 38 business features as today, with the
  non-mutating refactor and the feature contract
  ([data-architecture.md](../architecture/data-architecture.md)).
- **Categorical features (R2 experiment):** XGBoost native categoricals and
  one-bin-per-category WOE for the scorecard, with rare categories merged.
  Kept only if CV AUC does not drop and calibration is no worse; the measured
  effect is reported either way. A kept change means a new contract version
  and a new model version.
- Gender stays excluded from model inputs. Age is retained, conditional on the
  fairness findings and on age never appearing in reason codes. This is an
  open decision.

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
holdout and protocol. A candidate is eligible for promotion only if all of the
following hold:

1. Holdout AUC is not lower than the champion's beyond the paired-bootstrap
   interval of the difference.
2. Calibration: ECE ≤ 0.01, |relative mean-PD gap| ≤ 5%, and no more
   decile flags than the champion.
3. Capacity metrics at the policy's capacity (precision@K, recall@K, lift)
   are not worse beyond their intervals.
4. The fairness audit has been run and its findings written up.
5. Serving-parity and bundle-integrity tests pass.

These are proposed defaults, to be confirmed at the first promotion.

**Online** (after promotion):

- The **champion** (initially the scorecard) drives PD, risk band and
  recommendation.
- The **challenger** (XGBoost) is scored in shadow on every application and
  stored. It never changes the recommendation directly. A policy may use
  champion–challenger disagreement (different risk band, not a different
  rank) as a mandatory referral rule. That gives a human a second look where
  the nonlinear model sees more risk. Existing analysis shows the cell flagged
  only by XGBoost defaults at 2.3× the base rate (seed-42 split), so this rule
  is expected to matter. Its effect is measured, not assumed.
- Because a referral leads to human review, the challenger can add scrutiny
  but can never cause an automated adverse outcome.
- Agreement rates and disagreement-cell outcomes are monitored and inform the
  next promotion decision.

Repeated holdout use for successive candidates erodes its independence. Each
use is logged, and a candidate's report states how many prior model
selections used the same holdout.

## 6. Model bundle and registry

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
with monitoring (R2).

The loader requires the sha256 of `manifest.json` from outside the bundle,
verifies every file before parsing anything, and refuses unlisted files,
unsafe paths and library-version mismatches.

**Registry (MVP, Batch 2):** a `model_versions` table holds the bundle URI and the manifest hash (the trusted digest),
contract version, metrics summary, role and approval records. MLflow can be
added later for experiment tracking, keeping the table as the serving source
of truth ([decisions.md](../architecture/decisions.md)).

## 7. Decision: the scorecard is the initial champion

Decided by the project owner (ADR-004). The scorecard is the interpretable
champion baseline and XGBoost the nonlinear challenger.

| Consequence | How it is handled |
|---|---|
| The model that sets the PD also supplies the reason codes | Reason codes and PD stay consistent; no cross-model explanation caveat on the decision |
| Lower discrimination than XGBoost on the holdout (0.7490 vs 0.7799) | Disagreement referral routes cases XGBoost rates riskier to a reviewer; capacity metrics show the effect |
| 7 of 19 segments flagged for calibration gaps, including thin-file applicants | Shown in the model card. Thin-file and low-completeness applications are mandatory referrals in the default policy. Recalibration or segment terms are candidates for the next model version |
| Promotion of a challenger | Only through the section 5 gate on a reproducible run, with the explainability consequences documented |

## 8. Inference

- Online: load the champion and challenger bundles at startup (and on
  promotion) into memory. Build features, score, calibrate, explain. Pure
  CPU, no network calls.
- Batch: same code path in the worker, in chunks, pinned to the model version
  recorded on the job.
- Inference does not use `predict()`. Ranking and decisions use calibrated PD
  through the policy, never a 0.5 threshold.

## 9. Explainability

| Output | Source | Label shown to users |
|---|---|---|
| Scorecard points per feature, total score | WOE bin table of the scorecard (validated scorecard methodology: monotonic bins, PDO scaling, points parity test) | Exact; adds up to the total |
| Reason codes | Scorecard factors with the largest points shortfall vs the median applicant, mapped through a validated reason-code table | Stable code plus fixed plain-language text; protected attributes excluded |
| XGBoost challenger contributions | SHAP values for the challenger: tree SHAP via XGBoost's native `pred_contribs` at serving time; the `shap` library for offline global analysis | Explains the challenger's raw output (log-odds), not the calibrated PD or the decision |
| Rule trace | Decision engine | Exact rules evaluated and the one that fired |

**Reason-code mapping is validated**, not free-form. A versioned table maps
each scorecard feature to a code and its text. Tests check that every
selectable feature has a mapping, that no protected or excluded attribute can
be selected, and that the codes for a given input are deterministic. SHAP is
used where it is appropriate, which means explaining the tree model. It is
not the source of adverse-action reasons while the scorecard is champion.

No language model generates, selects or rewords reason codes or any other
explanation in the platform.

## 10. Monitoring and retraining

Monitoring signals ([evaluation-strategy.md](evaluation-strategy.md)):
score PSI, feature PSI, PD mean vs reference, agreement rate, and
delayed-label AUC and calibration once outcomes exist.

Retraining is **trigger-based and human-approved**, never automatic:

| Trigger | Action |
|---|---|
| Score PSI ≥ 0.25 or a top feature PSI ≥ 0.25 | Investigate; retraining candidate if confirmed |
| Delayed-label calibration flag (relative mean-PD gap > 5%, ECE > 0.01) | Recalibration candidate (calibrator only, same base model, new version) |
| Delayed-label AUC drop beyond the interval of the reference | Retraining candidate |
| New data or feature contract | Retraining candidate |

Every retrain produces a new candidate version and goes through the same
promotion gate. With a static public dataset, drift is demonstrated with
labelled, synthetic shifts of the holdout, not presented as observed drift.

## 11. Governance

- Each model version has a model card generated from `metrics.json` and
  `metadata.json`: purpose, data, exclusions, method, metrics with intervals,
  calibration flags, fairness findings, limitations.
- Promotion and retirement need an approver who is not the registrant.
  Approvals are audit events.
- A policy declares the PD contract it needs (calibrated PD, contract major
  version). Promoting a model that breaks an active policy's contract is
  refused.
