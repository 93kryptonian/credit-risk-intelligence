# Evaluation strategy

Status: revised 2026-12-11 (ADR-017). Most offline metrics below are already
computed by the existing pipeline (`ml/src/creditrisk_ml/evaluation.py`,
`ml/src/creditrisk_ml/calibration.py`). Metrics for explanations are planned
for Batch 2. Fairness, policy evaluation and online monitoring are deferred.
Everything here is **offline evaluation on a historical dataset**; the
application shows it only in the model information area, labelled that way,
and never as live performance.

## 1. Principles

- Default is rare (8.07%). Accuracy is never reported; a constant "no
  default" predictor scores 91.9%.
- **Model performance** (discrimination and calibration of PD) is reported
  separately from **review outcomes** (what the rules and analysts do with PD)
  and from **business scenarios** (money under assumptions). All three are
  labelled.
- Every headline metric has an interval. Bootstrap intervals over holdout rows
  are conditional on the fitted model and do not capture training
  variability. This is stated wherever they appear.
- The frozen holdout (seed 20261017) is used once per candidate, after all
  fitting.

## 2. Validation protocol

| Element | Setting | Status |
|---|---|---|
| Split | 80/20 stratified, seed 20261017, frozen | Exists |
| CV | Repeated stratified 5×2, seed 42, fold-local IV selection | Exists |
| Calibration selection | Nested cross-fitting on training rows | Exists |
| Holdout evaluation | Once per candidate, paired bootstrap (400) | Exists |
| Out-of-time | Not possible: no dates in the data | Stated limitation |

## 3. Metrics

### Discrimination

| Metric | Why |
|---|---|
| ROC-AUC with bootstrap CI | Ranking quality, threshold-free |
| PR-AUC (average precision) | Ranking quality concentrated on the rare positive class |
| CV AUC mean, fold SD and per-repeat means | Stability. Fold SD is not a standard error, because folds overlap |
| Gini (2·AUC − 1) | Familiar to credit-risk readers; derived, not separate evidence |
| KS statistic | Separation used in scorecard practice (new) |

### Calibration

| Metric | Flag (warning, not pass/fail) |
|---|---|
| Mean predicted PD vs observed rate (absolute and relative gap, with interval) | Relative gap > 5% |
| Expected calibration error, 10 equal-count bins | > 0.01 |
| Calibration intercept and slope | Reported |
| Brier score, log loss | Reported; compared to the base-rate predictor |
| Reliability table by PD decile | A decile whose observed rate is outside the interval of its predicted mean |
| Calibration by segment | Same rule per segment |

### Capacity-constrained ranking

Analysts work the review queue from the top, so how well PD ordering
concentrates defaults near the top is evidence that prioritisation helps. The
metrics below use a review capacity expressed as a share of applications
(illustrative default 15%). A hard capacity limit in the product is deferred;
the metrics remain valid for any share.

| Metric | Definition |
|---|---|
| Precision@K | Default rate among the top-K riskiest |
| Recall@K | Share of all defaults captured in the top K |
| Lift@K | Precision@K / base rate |
| Gain curve | Cumulative share of defaults captured vs share reviewed |
| Approved-book default rate | Default rate among applications not referred or declined |

Reported at a stated capacity and over a sweep (5–30%). Existing:
`capacity_analysis`, `business_impact_simulation`. Since Phase 1 Batch 1 the
sweep is computed on the holdout for both models (previously XGBoost only)
and stored in each bundle's metadata as `ranking_at_review_capacity`. Gain
curve and KS are new.

### Stability and segments

- PSI between reference and current score distributions. The reference is the
  holdout or OOF distribution, replacing today's in-sample training baseline.
- AUC and calibration per segment: data availability and thin file, number
  of external scores, age band, income band, contract type.

### Fairness (deferred)

For gender, age band and family status (used for auditing only, never as
features or in reason codes): AUC, calibration, review share and decline rate
per group, plus a proxy check (how well model features predict the
attribute). A gap above a rule of thumb (AUC gap > 0.03, relative calibration
gap > 20%) triggers a written caveat. The audit is exploratory and is not a
legal or regulatory fairness certification.

### Review outcomes (partly planned, Batch 2 API)

Portfolio analytics report the mix of system suggestions and analyst
recommendations, the override rate by reason, and the review queue's waiting
time. These are descriptive counts of what happened in the application. Default
rate by recommendation needs recorded outcomes, which are deferred, and
simulating a rule set on a historical cohort is deferred with policy
simulation.

### Business scenarios

Money figures (margin, review cost, illustrative expected loss with assumed
LGD and EAD = credit amount) are scenarios. They are always shown next to
their assumptions and never described as savings or realised loss. Loss
proxies are "proxy loss under the assumed LGD".

## 4. Test gates for model changes

| Gate | Where enforced |
|---|---|
| Leakage tests (noise-label CV, holdout tripwire) | Unit tests, CI |
| Calibration positive and negative controls | Unit tests, CI |
| Serving parity on the full holdout | Run by every training run (`serving_parity.json`); implemented in Batch 1 |
| Bundle integrity (hashes, library versions, contract) | Bundle loader; the trusted digest comes from the model reference |
| Explanation reconstruction (scorecard exact, XGBoost within tolerance) | Tests on a real bundle; planned, Batch 2 |
| Criteria for replacing the champion | Checklist ([modeling-strategy.md](modeling-strategy.md#5-model-selection-and-championchallenger)); standing rule, not a scheduled workflow |

## 5. Online monitoring metrics (deferred)

Not planned for the four batches: the project has no live traffic. Kept as
the design for a deployment that does.

| Metric | Window | Label needed |
|---|---|---|
| Score and PD distribution, PSI vs reference | Daily, weekly | No |
| Top-feature PSI and missing-rate drift | Weekly | No |
| Champion–challenger band agreement | Daily | No |
| Suggestion and recommendation mix, queue waiting time, overrides | Daily | No |
| AUC, PR-AUC, calibration, precision@K | When outcomes arrive | Yes (simulated feed in this project) |

PSI bands follow common practice: < 0.10 stable, 0.10–0.25 investigate,
≥ 0.25 significant shift. These are conventions, not validated thresholds
for this portfolio.
