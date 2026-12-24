# Scope and roadmap

Status: product-first direction and decisions D1–D6 accepted 2026-12-11
([ADR-017](../architecture/decisions.md#adr-017-product-first-direction-and-four-batch-roadmap)).
Batch 1 is implemented and committed. The MVP (the backend, the frontend and
the Docker Compose stack, formerly Batches 2–4) was then built as one delivery
and is implemented and tested; see [MVP as built](#mvp-as-built).

**Not validated for real lending decisions.** The models were trained on a
public competition dataset and nothing in this roadmap changes that.

The goal is a complete, useful credit-analysis application for credit
analysts ([product-requirements.md](product-requirements.md)). The roadmap has
four batches. Technology is introduced when a product need calls for it, and
infrastructure work that does not serve the analyst is deferred (see
[Deferred work](#deferred-work)).

| Batch | Theme | Status |
|---|---|---|
| **1** | ML core and scoring | **Implemented and committed** (`957b331`, branch `phase-1/batch-1-ml-core`) |
| **2** | Backend and credit intelligence | Planned (scope prepared below; not started) |
| **3** | Frontend and analyst workbench | Planned |
| **4** | Product integration and deployment | Planned |

Each batch has an objective, scope, non-scope and acceptance criteria, then
one consolidated verification gate and an owner review before the next batch.

## Batch 1: ML core and scoring (done)

**Objective.** Turn the offline pipeline into a library that can serve
predictions identical to training and export versioned model bundles.

**Delivered.** Installable `creditrisk_ml` package (src layout); shared
training and serving feature derivation; versioned feature contract;
reproducible training with the methodology, seeds and parameters of record;
WOE + logistic scorecard and XGBoost, each with a calibrator; JSON-only
versioned bundles with per-file SHA-256 and a trusted manifest digest supplied
from outside the bundle; typed PD scoring contract (single and batch use the
same code); training-serving parity check on the full holdout. Details:
[model-bundle.md](../ml/model-bundle.md),
[phase1-batch1-reproduction.md](../ml/reproducibility/phase1-batch1-reproduction.md).

**Status (2026-12-11).** Committed as `957b331` on branch
`phase-1/batch-1-ml-core`. The 222 tests, 92% line coverage, ruff and
gitleaks results below were measured locally. The workflow now also runs on
pushes to `phase-1/*` branches and can be started manually
(`workflow_dispatch`); GitHub Actions holds the CI record.

| Criterion | Result |
|---|---|
| 1 Existing tests unchanged except imports | Met: the 93 original tests pass; in their files only imports and module docstrings changed. Two new tests were appended (empty-segment cases of a defect fixed in this batch) |
| 2 Run of record reproduced within ±0.0005 | Met: holdout AUC 0.749018 / 0.779890, calibrated ECE 0.003701 / 0.002729; bit-identical to the original run output except the documented integer-score AUC fix. One environment, one machine; Python 3.11.7 against the lockfile's 3.11.14 |
| 3 Serving parity on ≥ 1,000 holdout rows | Met: all 61,503 holdout rows, maximum PD difference 0.0, scorecard points identical, feature matrix identical |
| 4 Loader refuses modified file and library mismatch | Met (tests), plus missing, unlisted, symlinked and unsafe-path files, wrong manifest digest, unsupported format version |
| 5 Builder non-mutating; partial inputs score with completeness | Met (tests) |
| 6 Reason codes exclude protected attributes | **Moved to Batch 2** with explanations |
| 7 Point-in-time checks on real data, counts recorded | Met: 0 event timestamps after application in every history table |

Deviations from the Phase 0 plan:

- **Explanations deferred to Batch 2.** Batch 1 delivers `PDScorer`, which
  returns a calibrated PD only. Points breakdown, SHAP and reason codes come
  with the explanation work in Batch 2.
- **`ml/credit_risk_model.py` removed** rather than kept. Its only consumer
  was a test. The entry point is `creditrisk-train`. The package is
  `ml/src/creditrisk_ml` (src layout).
- **Pandera not adopted** (ADR-016). The serving contract and the
  point-in-time scan are plain pandas.
- **joblib replaced by JSON-only bundles** (ADR-015).
- **mypy not added to CI.** Deferred by decision D6.

## Batch 2: Backend and credit intelligence

Planned; not started. Implementation begins only after the owner approves
this scope.

**Objective.** The application foundation: an API that stores applicants and
applications, scores them with the existing models, explains the result,
queues every application for analyst review and records the analyst's
recommendation, on PostgreSQL.

**Technology.** Python, FastAPI, PostgreSQL, the existing `creditrisk_ml`
package. Pydantic v2, SQLAlchemy 2 and Alembic are the supporting libraries.
Nothing else is added without a stated need.

**Scope, in build order.**

1. **Explanation layer and reason codes** (in `creditrisk_ml`, no HTTP or
   database knowledge).
   - One explanation structure for both models: what is explained, unit,
     baseline, contributions with direction, reconstruction error, model and
     bundle identity.
   - Scorecard: points breakdown from the actual scorecard arithmetic, kept
     against the typical-applicant (median-bin) baseline of the existing
     method. Contributions add up to the score exactly.
   - XGBoost: tree SHAP from the loaded bundle's model, in log-odds of the raw
     output, reconstructed within a tolerance measured on the real bundle.
   - Reason codes: a versioned catalog; ranking and tie-break rules;
     duplicates suppressed; **eligibility classes** from decision D3
     ([product-requirements.md](product-requirements.md#6-protected-attributes-and-explanation-eligibility)).
     Barred features stay in the explanation, marked as not used as a reason.
   - **Deliver the initial feature classification and the catalog wording for
     the owner's review** before they are treated as final.
2. **PostgreSQL and migrations.** Schema and Alembic migrations from
   [database-design.md](../database/database-design.md), including the
   demonstration history profiles.
3. **Backend foundation.** App factory, configuration, structured logging with
   request IDs, error responses, login and the two roles (D1).
4. **Applicants and applications.** Create, validate, search and filter.
   Core-field form model plus a linked demonstration history profile (D4);
   the full-contract path stays available to integrations. Data completeness.
5. **Scoring integration.** Model references in the database with the trusted
   digest; bundle loading; an assessment service that scores both models,
   explains, applies the risk rules and stores an immutable assessment;
   duplicate and inconsistency prevention. The model information endpoint
   carries the limitations text.
6. **Risk assessment workflow.** Deterministic rules: risk band, review flags
   and a system suggestion. Status lifecycle. **Every application enters the
   queue; there is no bypass (D2).**
7. **Analyst workflow.** Queue ordering, take and release, recommendation,
   notes, override with reason code and justification, append-only history.
8. **Dashboard and portfolio endpoints.** Aggregates from stored assessments
   and recommendations.
9. **Demonstration data and seed.** See the strategy below.

**Non-scope.** Frontend; realistic demonstration data (Batch 4); batch CSV
scoring; policy approval workflows; monitoring; changing, retraining or
removing any model feature; mypy (D6); deployment beyond a local database for
tests; publishing any model bundle (D5).

### Demonstration data and seed strategy

- **Scoring bundles are local.** The demonstration bundle is built by the
  owner from their own copy of the competition data with `creditrisk-train`.
  No bundle, competition row or file derived from them is committed or
  published (D5). The backend finds the bundle through configuration and the
  digest recorded in `model_versions`.
- **Tests do not need the real data.** Unit and API tests use small synthetic
  fixtures or a tiny bundle trained on synthetic frames. Tests that need the
  real run of record are marked and skipped when it is absent, so CI stays
  green without it.
- **Demonstration history profiles** are a seeded reference table of a few
  synthetic credit-history aggregate sets (for example thin file, clean
  record, recent delinquency, heavy utilisation). The application form
  selects one; its values are copied into the application's immutable
  history snapshot (D4). The profiles contain no competition rows.
- **Development seed** (Batch 2): a command that creates two users, a few
  dozen synthetic applicants and applications spread over the profiles and
  statuses, and scores them with the local bundle if present. It is
  idempotent and refuses to run against a database it did not create unless
  told to. Seed data is clearly marked synthetic and uses no real
  identifiers.
- **Realistic demonstration data and screenshots** are Batch 4 and use
  synthetic data only.

**Acceptance criteria.**

1. Scorecard contributions sum to the scorecard score exactly. XGBoost
   contributions plus the baseline reconstruct the raw model output within a
   documented tolerance on a real bundle. Both are tested.
2. Reason codes are deterministic for a given record. Barred and
   barred-pending features, including aliases and derived features, never
   appear in reason-code output (tests, including indirect paths), while the
   same features still appear in the full explanation, marked as not used as a
   reason. A feature absent from the classification is barred-pending (test).
3. An assessment records the model id, version and manifest digest of each
   model, the contract version, the feature-vector hash and the rule-set
   version. Re-scoring identical inputs returns the existing assessment; one
   assessment is current per application (tests).
4. A bundle loads only with its trusted digest taken from the database. A wrong
   digest or missing file makes scoring unavailable with a clear error (test).
5. No application reaches a recommended state without an analyst, and a
   low-risk application still enters the queue (test). A departing
   recommendation without a reason code and justification is rejected. Review
   history cannot be edited (tests).
6. An application can be submitted with core fields and a history profile
   only; the stored snapshot records its source (test).
7. Every route is covered by an access test for each role.
8. Integration tests run against PostgreSQL. The OpenAPI document is generated
   and a snapshot is committed.
9. A seeded synthetic application goes through score, explain, queue, take and
   recommend using only the API.
10. The 222 Batch 1 tests still pass unchanged.
11. No bundle, competition data or secret is added to Git (checked in the
    gate).
12. API, database and explanation documents match the implementation.

## Batch 3: Frontend and analyst workbench

**Objective.** The complete analyst-facing experience, usable by someone with
no ML background ([ux-requirements.md](ux-requirements.md)).

**Technology.** React, TypeScript, Vite, Tailwind CSS, shadcn/ui. A typed API
client generated from the Batch 2 OpenAPI document. Data-fetching, table,
chart and form libraries are chosen in this batch against the screens'
needs.

**Scope.** Six areas: dashboard; application management (search, filter, sort,
status); applicant and application detail with the risk assessment and
explanation; credit assessment view (scorecard contributions, second-opinion
explanation, reason codes); analyst workbench (queue, notes, recommendation,
override with justification, history); portfolio analytics. Login. A model
information area for the technical detail kept off the analyst screens.

**Non-scope.** New backend capabilities beyond what screens strictly need;
deployment.

**Acceptance criteria.**

1. All six areas work against the Batch 2 API with seeded data.
2. The analyst workflows W1–W5 can be completed without leaving the
   application.
3. Analyst screens use the vocabulary in the UX terminology table; technical
   terms appear only in the model information area (checklist review).
4. Empty, loading and error states exist for every data-driven screen.
5. Layouts work at phone, tablet and desktop widths.
6. Component tests cover the explanation visual, the recommendation form with
   the override rule, and the queue ordering.
7. Basic accessibility checks pass (contrast, keyboard operation, status not by
   colour alone).

## Batch 4: Product integration and deployment

**Objective.** A finished, demonstrable product. Complete and polish, do not
over-engineer.

**Scope.**
- Frontend, backend and database integrated; an end-to-end check of workflows
  W1–W5 against the running stack.
- Realistic demonstration data (synthetic). The scoring bundle stays local
  (D5); the Compose setup documents how to build and mount it.
- User-friendly validation messages, error handling, empty and loading states.
- Basic application logging.
- Responsive UI review.
- Docker Compose for the whole stack; local setup instructions.
- Deployment instructions for a single host or container platform with
  managed PostgreSQL.
- Product documentation and a README with screenshots from synthetic data.
- Portfolio demonstration preparation: a short walkthrough script.
- Documentation consistency review.

**Non-scope.** Kubernetes, multi-service deployment, observability stacks,
automated infrastructure provisioning.

**Acceptance criteria.**

1. `docker compose up` brings up a working application seeded with
   demonstration data, following only the README.
2. The end-to-end workflow check passes.
3. Documentation describes only what exists, and each capability is marked as
   implemented, planned or deferred.
4. Any paid cloud resource is created only with the owner's approval.

## Deferred work

Kept as options with the trigger that would justify them. None is planned.

| Deferred item | Why deferred | Reconsider when |
|---|---|---|
| Batch CSV scoring and background worker | Analysts review one application at a time; synchronous scoring is enough | A workflow needs bulk scoring of many applications at once |
| Policy approval lifecycle, simulation, decision replay | One persona; a versioned rule set covers the product | Several teams share the application or governance requirements appear |
| Capacity-limited queue (K cases per period, held cases) | Prioritised ordering covers the analyst need | The product needs to model a fixed review team capacity |
| Model promotion workflow and registry approvals | Model references with a trusted digest are enough | Models are retrained regularly |
| Monitoring: drift, delayed-label performance, alerts, Prometheus and Grafana | The project has a static public dataset and no live traffic | The application serves live traffic |
| Audit hash chain | Append-only history is enough for the demonstration | Tamper evidence becomes a stated requirement |
| Fairness audit | Needs owner decisions on groups and thresholds | Before any claim about fair treatment is made |
| Categorical features; LightGBM; expected loss under assumed LGD | Model improvements, not product needs | A model-improvement batch is approved |
| MLflow, Airflow, Redis, Celery, Kafka, Kubernetes, DuckDB, Pandera | No demonstrated requirement | A stated requirement the simpler option fails |

## Decisions

Accepted by the owner on 2026-12-11 and recorded in
[ADR-017](../architecture/decisions.md#adr-017-product-first-direction-and-four-batch-roadmap).

| # | Decision | Effect |
|---|---|---|
| D1 | Two roles: Analyst and Administrator, with login | Separation of duties and approvals stay deferred |
| D2 | No queue bypass in the MVP | Every submitted application enters analyst review, whatever its risk |
| D3 | `AGE_YEARS`, `DAYS_BIRTH` and currently unclassified sensitive features are excluded from adverse reason codes; their influence is not concealed | Three separate properties: model input, explanation visibility, reason-code eligibility. Complete explanation shown; barred features marked "Not used as a reason". Model limitation documented ([section 6](product-requirements.md#6-protected-attributes-and-explanation-eligibility)) |
| D4 | Simple application form with core fields and linked demonstration history | Analysts never enter the 186 raw features (104 application, 82 history). The API keeps the full contract |
| D5 | No model bundle trained on competition data is published until redistribution rights are verified | Local demonstration bundle; tests use synthetic fixtures; public artifacts use synthetic data |
| D6 | mypy deferred | Ruff, tests, coverage and secret scanning remain the gates |

Additional decisions: the existing scorecard baseline methodology is kept;
no model feature is removed without retraining and evaluation; the platform
is not validated for real lending decisions; recommendations stay
human-controlled, with a written justification for overrides.

### Still open

| Item | Needed from the owner | When |
|---|---|---|
| Initial feature classification (eligible, barred-protected, barred-pending) | Review of the proposed table, in particular the region rating, the family counts, the external scores and the employment-tenure note | Delivered with the first Batch 2 work package; reason codes are not final before it |
| Batch 2 detail: reason-code catalog wording, the override reason list, the risk-rule cut points and the flag thresholds (illustrative until set) | Review | During Batch 2, before the rules and catalog are treated as final |
| Merge decision | Review of the branch and a pull request into `main` once CI is green | When the owner chooses |
| Redistribution rights of the competition data | Verification by the owner (D5) | Before any bundle or derived artifact is published |

## Risks

| Risk | Mitigation |
|---|---|
| Re-running the full pipeline is slow (Batch 1 run: about 10 minutes on a developer laptop; the earlier calibration run: about 70 minutes) | Run the full pipeline once per batch gate; reuse the keyed feature cache |
| Explanations that do not reflect the model (for example SHAP read as calibrated PD, or reason codes from the wrong sign) | Explicit output space and unit on every explanation; reconstruction tests on real bundles; sign convention tests |
| The interface is too technical for the intended user | Terminology table and the Batch 3 checklist; technical detail confined to the model information area |
| Frontend work grows without bound | The six screens and the Batch 3 criteria define done |
| Model artifacts derived from competition data | D5: nothing is published until rights are verified; the local build path always works |
| The scorecard uses age and age-derived features, and reason-code exclusion can be misread as removing them | D3: the complete explanation is shown; the limitation is stated in the model information area and the README |
| Repeated use of one holdout for successive model choices | Holdout uses are logged and stated in each model report |

## MVP as built

Status words: implemented and tested (the results are in the testing strategy); verified locally, with GitHub Actions as the CI record.

- **Backend** (`backend/`): FastAPI, SQLAlchemy 2, Alembic, PostgreSQL. Scoring
  and explanation go through `creditrisk_ml`; the backend contains no feature
  derivation or scoring logic.
- **Frontend** (`frontend/`): React, TypeScript, Vite, Tailwind CSS, shadcn/ui.
  Screens: sign in, dashboard, review queue, applications (search, filters,
  sorting, paging), new application, application detail (risk assessment,
  applicant and loan, review, history), edit details with reassessment,
  portfolio, about the models, administration (users, versioned review rules).
- **Compose** (`compose.yaml`): PostgreSQL, API, and nginx serving the web app
  and proxying `/api`. Model bundles are mounted read-only and never enter an
  image or Git.
- **Demonstration data**: 72 synthetic applications created by
  `creditrisk-admin seed` (fixed seed), scored by the real model, with replayed
  analyst activity. They are marked as synthetic in the UI.

Differences from the plan above:

- `SCORED` is recorded as an event (`ASSESSED`), not as a status.
- `PUT /applications/{id}/details` was added so details can be corrected and the
  application reassessed; `INFORMATION_RECEIVED` returns it to the queue.
- `attribute_overrides` and `history_snapshot` are accepted by the API for
  integrations; the form uses `history_profile_key`.
- "Information provided" is defined over six optional items (goods price, three
  external scores, phone-change date, credit history). It is separate from the
  models' own input completeness.
- `GET /portfolio/summary` was added for the portfolio page.
- The command-line tool is `creditrisk-admin` (`migrate`, `bootstrap`, `seed`,
  `create-user`).
- Static typing with mypy is deferred (decision D6).

Not implemented: reassessment triggered automatically by a new model or rule
version (it happens when an analyst opens "Check for a newer assessment" or
edits details), hosted deployment, monitoring, any validation on real lending
data.
