# Testing strategy

Status: the ML library suite has 222 tests, all passing on 2026-12-11
(267 s locally; line coverage 92% of `creditrisk_ml`). That is the original
93 plus 129 added in Phase 1 Batch 1:

- bundle integrity (39)
- scoring contract and inference (47)
- feature contract and shared derivation (20)
- end-to-end training on synthetic data, including a two-run determinism
  check (12)
- package (9)
- two regression tests (2)

Everything outside the ML library is planned (revised 2026-12-11 for ADR-017).
`pytest.ini` filters only two named third-party deprecation warnings; every
other warning is shown.

## 1. Principles

- Test behaviour and invariants, not implementation details.
- Test where a mistake would hurt the analyst: wrong or inconsistent scores
  and explanations, a protected attribute appearing as a reason, an override
  without a justification, a lost or altered record. Do not chase coverage in
  glue code.
- Tests that guard against leakage measure leakage (for example, noise-label
  AUC) rather than check structure. This is existing practice and is kept.
- No test needs the Kaggle data or network access. The training tests run the
  full workflow on a small synthetic dataset (`tests/conftest.py`, session
  fixture). Real-data checks (reproduction, parity on the full holdout,
  point-in-time counts, and from Batch 2 explanation reconstruction on the
  real bundles) run locally, and their results are recorded in
  `docs/ml/reproducibility/`. Synthetic fixtures are never presented as
  real-data evaluation. Per decision D5, no bundle
  trained on competition data is committed or published, so CI cannot hold
  one: tests that need a real bundle are marked and skipped when it is absent,
  and the backend tests use a small bundle trained on synthetic frames.
- Targeted tests while developing, the full suite at batch completion.
- CI runs on pushes to `main` and on pull requests into `main`. Feature
  branches get CI through a pull request (or a manual run, once the
  `workflow_dispatch` trigger is committed).

## 2. Test layers

| Layer | Scope | Tools | Status |
|---|---|---|---|
| Unit: ML library | WOE, IV, scorecard points, CV protocol, calibration controls, PSI, capacity metrics | pytest | **Exists** |
| Data validation | Serving feature contract (types, nullability, unknown and leakage fields, ranges), point-in-time scan, feature-cache key, grain | pytest (contract in plain pandas, ADR-016) | **Exists** (Batch 1) |
| Model validation | Bundle integrity and refusal cases, training-serving parity, scoring contract, end-to-end training on synthetic data, determinism across two runs | pytest | **Exists** (Batch 1) |
| Calibration | Positive and negative controls, holdout tripwire, method rule | pytest | **Exists** |
| Explanation | Scorecard points reconstruction, XGBoost contribution reconstruction on a real bundle, direction and unit semantics, reason-code determinism, ranking and tie-break, duplicate suppression, eligibility and alias exclusion, no caller-input mutation | pytest | Planned (Batch 2) |
| Unit: backend domain | Risk rules (bands, flags, suggestion, priority), override rule, status transitions | pytest, Hypothesis for the rules | Planned (Batch 2) |
| Integration | Services with a real PostgreSQL: transactions, constraints, duplicate prevention, one current assessment per application, insert-only tables | pytest, a PostgreSQL service container in CI | Planned (Batch 2) |
| API | Route-level access tests for every endpoint and role; validation errors; OpenAPI snapshot comparison | pytest, FastAPI test client | Planned (Batch 2) |
| Frontend component | Explanation visual, recommendation form with the override rule, queue ordering, empty, loading and error states | Vitest, Testing Library | Planned (Batch 3) |
| Accessibility | Contrast, keyboard operation, status not by colour alone | Automated checks plus a manual pass | Planned (Batch 3) |
| End-to-end | Workflows W1–W5: queue, application, assessment, recommendation and override, history | A browser test runner against the Compose stack | Planned (Batch 4) |

## 3. Critical test cases

**Explanations and reason codes (Batch 2)**
- Scorecard: base points plus factor points equal the score exactly.
- XGBoost: baseline plus contributions reconstruct the raw output within the
  documented tolerance, on a real bundle, for a single record and for a batch.
- Each explanation states its output space and unit; none is presented as
  adding up to the calibrated PD.
- Direction is correct for both models (higher scorecard points lower the
  estimated risk; positive log-odds contributions raise it).
- Same record, same bundle: identical explanation and reason codes.
- Reason codes: only `raises_risk` contributions; ranking by size with a stable
  tie-break; one code per catalog entry even when several features map to it;
  at most the configured limit.
- Barred features (age and its aliases `AGE_YEARS`, `DAYS_BIRTH`, age-derived
  `EMPLOYED_RATIO`, and the barred-pending features), and any feature with no
  classification entry, never appear in reason codes, directly or through a
  catalog alias.
- The same barred features **do** appear in the complete explanation with
  `reason_eligible = false`, and the complete list still reconstructs the
  explained output.
- Every feature of both models has a classification entry or is barred-pending
  by default; adding a feature without an entry fails closed.
- Contributions are finite; feature identifiers are all in the contract; no
  leakage field; model and contract versions match the bundle.

**Scoring and assessments (Batch 2)**
- Assessing the same application, inputs, models and rule set twice returns
  the same assessment (no duplicate row).
- Changed inputs or a new model version create a new assessment and supersede
  the previous one; exactly one is current under concurrent requests.
- An assessment has all its model results, or does not exist.
- A bundle with a wrong trusted digest, a modified file or a mismatched library
  is refused with `MODEL_UNAVAILABLE` (builds on the Batch 1 loader tests).
- Partial-input rows score and report completeness.

**Risk rules and review (Batch 2)**
- Rules are deterministic: same rule set and inputs, same outcome (property
  test).
- Band boundaries land in the documented band; a flag changes *approve* to
  *refer* and never creates *decline*; the challenger only affects the
  `MODELS_DIFFER` flag.
- No application reaches *recommendation recorded* without an analyst.
- An override without a reason and justification is rejected, at the API and by
  the database constraint.
- A recommendation against a superseded assessment is rejected.
- Taking an application is exclusive; a second analyst gets a conflict.
- Review events are insert-only.

**Access and privacy (Batch 2)**
- Every route is covered by an access test for each role and unauthenticated
  use.
- The input contract rejects direct identifiers and `gender`.
- Logs contain no request bodies or feature values.

**Frontend (Batch 3)**
- The recommendation form blocks submission of an override until a reason and
  justification are given.
- Technical terms from the UX terminology table do not appear on analyst
  screens (checklist plus a text search test).

## 4. Coverage and gates

| Gate | Threshold |
|---|---|
| Line coverage | ML package 92% at Batch 1; new backend and ML code at least 80%, aiming higher on explanations, rules and the review workflow |
| Lint | ruff; eslint and `tsc --noEmit` for the frontend |
| Types | mypy is deferred (decision D6); typed interfaces are still written and reviewed, and the OpenAPI snapshot guards the API contract |
| Contract | No unversioned breaking OpenAPI change |
| Security | No secrets detected (gitleaks); no known high or critical vulnerabilities in pinned dependencies |

## 5. CI pipeline (target)

1. Lint (Python, and TypeScript from Batch 3).
2. Unit tests with coverage.
3. Integration and API tests with a PostgreSQL service container (Batch 2).
4. OpenAPI snapshot comparison (Batch 2).
5. Frontend tests and build (Batch 3).
6. Container image build and the end-to-end workflow check on the Compose
   stack (Batch 4; on `main` and release tags).
7. Dependency and secret scanning.

Today's workflow runs steps 1 and 2 (ruff and pytest with coverage) for the
ML package.

## 6. As built (MVP), verified locally on 2026-12-21

| Suite | Result |
|---|---|
| ML package (`ml/tests`) | 247 passed: the original 222 plus 25 for explanations and reason codes |
| Backend (`backend/tests`) against the real local bundles | 196 passed |
| Backend against bundles trained on the synthetic dataset (the CI path) | 196 passed |
| Frontend type check and production build | passed |
| End-to-end (Playwright, Chromium) against the Vite dev server | 11 passed (plus the phone-layout test) |
| End-to-end against the Docker Compose stack | 12 passed |
| ruff (`ml`, `backend`) | clean |
| gitleaks over new and changed paths | no findings |

The backend tests need PostgreSQL (`CRI_TEST_DATABASE_URL`); `CRI_TEST_BUNDLE_RUN`
selects real bundles, otherwise small models are trained on the synthetic data.
They cover authentication and roles, application intake, scoring integration,
explanation and reason-code behaviour (barred factors stay visible and are never
reason codes), assessment persistence and de-duplication, the recommendation
workflow and override justification, insert-only triggers, migrations, seeding
and analytics.

The end-to-end tests drive a running stack: set `E2E_BASE_URL`, `E2E_PASSWORD`
(the demonstration password) and, to reuse an installed browser,
`PW_CHROMIUM_PATH`. Not yet covered: component-level frontend tests, and
accessibility auditing beyond roles and labels. The table above records local
runs; the CI workflow (ml, backend and frontend jobs) records its own results in
GitHub Actions.
