# Architecture decision log

Each entry has a status: **Accepted** (in force), **Proposed** (awaiting the
owner's approval) or **Superseded**. New decisions are appended; earlier
entries are not rewritten except to change their status.

| ID | Decision | Status |
|---|---|---|
| ADR-001 | Modular monolith: React + TypeScript + Vite frontend, FastAPI backend, PostgreSQL | Accepted |
| ADR-002 | Evolve `ml/src/` into an installable `creditrisk_ml` package shared by training and serving | Accepted |
| ADR-003 | Models output risk estimates (calibrated PD); a deterministic policy engine produces recommendations | Accepted |
| ADR-004 | WOE + logistic scorecard is the interpretable champion baseline; XGBoost is the nonlinear challenger; final selection after reproducible evaluation | Accepted |
| ADR-005 | Versioned model bundle plus a PostgreSQL registry table; MLflow not introduced without a demonstrated requirement | Accepted |
| ADR-006 | Policies are immutable, versioned JSON documents with approval and replay | Proposed |
| ADR-007 | No automated adverse credit decisions in the initial platform | Accepted |
| ADR-008 | No LLM in the scoring, decision or explanation path | Accepted |
| ADR-009 | Serving accepts application attributes plus a pre-aggregated history snapshot | Proposed |
| ADR-010 | Background jobs from a PostgreSQL table; no Celery, Redis, Airflow or Kubernetes without a demonstrated requirement | Accepted |
| ADR-011 | Prometheus/Grafana deferred to R2; structured logs and `/metrics` in MVP; DuckDB not introduced without a demonstrated requirement | Accepted |
| ADR-012 | React + TypeScript + FastAPI replaces the earlier Streamlit reviewer-app direction | Accepted |
| ADR-013 | Explainability: validated scorecard methodology and reason-code mapping; SHAP for XGBoost where appropriate | Accepted |
| ADR-014 | LightGBM is an optional, evidence-dependent challenger | Accepted |
| ADR-015 | Model bundles contain JSON and CSV only (no pickle); the manifest digest is supplied from outside the bundle | Accepted |
| ADR-016 | Feature contract validated inside `creditrisk_ml` with pandas, not Pandera; unknown fields are rejected | Accepted |

## ADR-001 Modular monolith

**Context.** One owner, one database, strong consistency between prediction,
decision and audit records. **Decision.** React + TypeScript + Vite single-page
frontend; one FastAPI deployable plus a worker process from the same codebase;
PostgreSQL. Module boundaries are enforced with import contracts.
**Consequences.** Simple deployment and transactions; extraction later is
possible but not planned. **Rejected:** microservices (no independent scaling
or team need).

## ADR-002 Shared ML package

**Context.** Training-serving skew is the main correctness risk; today's
`ml/src/` is imported by path. **Decision.** Move `ml/src/` into
`ml/creditrisk_ml` (installable). Serving imports the feature builder and
bundle loader from it. `ml/credit_risk_model.py` stays as a compatibility
entry point. **Consequences.**
One feature implementation. The move must not change behaviour: the existing
tests and a pinned-run comparison prove it.

**Implementation note (Phase 1 Batch 1).** Implemented as a src layout,
`ml/src/creditrisk_ml`, installed with `pip install -e ".[train,dev]"`.
Two deviations from the text above: `ml/credit_risk_model.py` was removed
rather than kept, because its only consumer was a test; the training entry
point is now the `creditrisk-train` console script (`creditrisk_ml.cli`).
The existing tests pass with only their imports changed; the pinned-run
comparison is recorded in
[phase1-batch1-reproduction.md](../ml/reproducibility/phase1-batch1-reproduction.md).

## ADR-003 PD out, decisions from policy

**Context.** The existing project already refuses `predict()` and a 0.5
threshold. Calibration (Step 1b) now gives PD that matches observed rates on
the holdout. **Decision.** Models emit calibrated PD and explanations only.
Bands, thresholds, capacity and referral rules live in policy versions.
**Consequences.** Policies change without retraining; model changes need a
compatible policy.

## ADR-004 Champion and challenger

**Context.** Scorecard: holdout AUC 0.7490, 7 of 19 segments flagged for
calibration gaps. XGBoost: holdout AUC 0.7799, 1 of 19 flagged (quoted from
the reproducibility records). **Decision.** The WOE + logistic scorecard is
the interpretable champion baseline: it sets the PD and band and supplies the
reason codes. XGBoost is the nonlinear challenger, scored in shadow mode. It
can trigger a referral to human review through a disagreement rule. Final
model selection happens after reproducible evaluation through the promotion
gate ([modeling-strategy.md](../ml/modeling-strategy.md#5-model-selection-and-championchallenger)).
**Consequences.** PD and reasons come from one transparent model. The
accuracy gap and the segment calibration flags are disclosed in the model card
and partly mitigated by disagreement and thin-file referrals.
**Rejected for now:** XGBoost as champion (reasons would come from a
different model than the PD).

## ADR-005 Registry without MLflow in MVP

**Context.** MVP needs version traceability, integrity and approval, not
experiment tracking. **Decision.** Bundle with per-file sha256 and metadata,
plus a `model_versions` table as the serving source of truth.
MLflow is not introduced without a demonstrated requirement. The expected
trigger is regular retraining or challenger experiments that need tracked
comparison. Even then the table stays authoritative for serving.

## ADR-006 Policy as versioned data

**Decision.** Policies are Pydantic-validated JSON stored immutably with a
hash. Lifecycle DRAFT → APPROVED → ACTIVE → RETIRED, with a second-person
approval. Every decision stores the policy version. Replay re-runs the pure
engine. **Rejected:** rules in code (needs a deployment to change), or a
general-purpose rules engine (more than the rule set needs).

## ADR-007 No automated adverse decisions

**Context.** Adverse decisions affect applicants most and need human
accountability. **Decision.** The platform produces risk estimates and policy
recommendations. A `DECLINE` recommendation is always routed to a reviewer,
who makes the decision. Policies cannot switch this off in the initial
platform. Approval below the approve threshold may be automatic, and the
policy can configure that. **Consequences.** Declines consume review
capacity, and the capacity metrics show this. Revisiting this decision would
need an explicit owner decision and a new ADR.

## ADR-008 No LLM in the platform

**Decision.** No language model scores, decides, selects or writes reason
codes or explanations. Reason codes are deterministic (ADR-013). The
pipeline in this repository contains no LLM integration, and none is planned
for the scoring, decision or explanation path.

## ADR-009 Serving input = attributes + history snapshot

**Context.** The models use aggregates of six history tables; an online
system would get these from a bureau or internal history service.
**Decision.** API accepts application attributes plus a pre-aggregated,
timestamped history snapshot that follows the feature contract. **Rejected:**
raw history tables per request (heavy, and no source exists in a demo).

## ADR-010 Jobs on PostgreSQL

**Decision.** Batch scoring and scheduled snapshots run in a worker that
claims rows with `FOR UPDATE SKIP LOCKED`. **Rejected without a demonstrated requirement:**
Celery and Redis (an extra datastore for a few jobs), Airflow (a scheduler
platform for a handful of tasks), and Kubernetes (one-node compose and a
managed container platform suffice).

## ADR-011 Operational monitoring staged

**Decision.** MVP: JSON logs, request IDs, `/metrics`. R2: Prometheus and
Grafana in a compose profile, with alert rules. Model monitoring is computed
from database records and shown in the app in either case. DuckDB is not
introduced unless measured query times on PostgreSQL require it.

## ADR-012 React + FastAPI instead of Streamlit

**Context.** A single-page Streamlit reviewer app was considered. The
platform scope (roles, review workflow, governance, audit) needs an API-first
backend and a multi-page client. **Decision.** React + TypeScript + Vite SPA
on the FastAPI API. **Rejected:** Streamlit (no role separation, weak fit for
a multi-step review workflow). Model-side work considered alongside it
(categorical features, expected loss under assumptions, fairness audit) is in
the roadmap.

## ADR-013 Explainability

**Decision.** Champion (scorecard) explanations use validated scorecard
methodology: monotonic WOE bins, PDO points scaling, and a parity test that
the published points add up to the score. Reason codes come from a versioned,
validated mapping of scorecard factors to codes and fixed text. Protected and
excluded attributes are never selectable. The XGBoost challenger is explained
with SHAP values (tree SHAP via XGBoost's native implementation at serving
time; the `shap` library offline), labelled as explaining the challenger's
raw output. **Rejected:** LLM-generated or LLM-reworded reason codes.

## ADR-014 LightGBM is optional

**Decision.** LightGBM is not a dependency. It is evaluated as an additional
challenger only if a question remains that XGBoost does not answer (for
example, native categorical handling or training time after categorical
features are added). It is adopted only if the same protocol shows a material
gain. No gain is assumed.

## ADR-015 JSON-only bundles, external trusted digest

**Context.** The Phase 0 design stored the fitted pipeline with joblib.
Unpickling executes code, so a tampered bundle would run arbitrary code at
load time, before any check on its content could help. A per-file checksum
list stored inside the bundle only detects accidental corruption: whoever can
change a file can also update the list. **Decision.** Bundles contain JSON
and CSV only. The scorecard is stored as bins, WOE values, integer points and
coefficients; XGBoost in its native JSON format; calibrators as parameters.
`load_bundle` requires the SHA-256 of `manifest.json` from the caller, checks
it in constant time, then checks every file's size and hash, refuses unlisted
files, unsafe paths and symbolic links, and only then parses. The runtime
library versions must match the recorded ones. **Consequences.** Loading
never executes stored code. Serving reimplements scorecard and calibrator
arithmetic, so a training-serving parity check on the full holdout is part of
every training run. The trusted digest needs a home outside the bundle: until
the registry exists it is supplied by whoever deploys; in Batch 2 it is
written once to `model_versions`. A library upgrade requires a new bundle.
**Rejected:** joblib or pickle with a checksum (checksum and payload are
changed together); skops (a dependency for a problem JSON already solves);
signing (needs key management, not justified before there is a deployment).
Details: [model-bundle.md](../ml/model-bundle.md).

## ADR-016 Contract validation inside the ML package

**Context.** The Phase 0 data architecture proposed Pandera for input
schemas. The serving contract has to be identical in training, the bundle and
the API, and has to be loadable from the bundle without importing training
code. **Decision.** `FeatureContract` is a plain dataclass serialised into
the bundle and validated with pandas and NumPy: field presence, dtype,
nullability, integer range, finiteness. Unknown fields and `TARGET` are
rejected rather than ignored, so a caller sending a renamed or extra column
finds out immediately. Values outside the observed training range are
reported per row, not rejected. Point-in-time checks on the raw history
tables are a training-time scan in `data.py`. **Consequences.** No new
dependency; one validation implementation for batch and single requests.
The API layer (Batch 2) maps the same contract to its request models instead
of defining a second schema. **Rejected:** Pandera (a dependency whose
features beyond these checks are not needed now; can be revisited for the
raw-data quality reports).
