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

Everything outside the ML library is planned. `pytest.ini` filters only two
named third-party deprecation warnings; every other warning is shown.

## 1. Principles

- Test behaviour and invariants, not implementation details.
- Tests that guard against leakage measure leakage (for example, noise-label
  AUC) rather than check structure. This is existing practice and is kept.
- No test needs the Kaggle data or network access. The training tests run the
  full workflow on a small synthetic dataset (`tests/conftest.py`, session
  fixture). Real-data checks (reproduction, parity on the full holdout,
  point-in-time counts) run inside a training run, and their results are
  recorded in `docs/ml/reproducibility/`.
- Targeted tests while developing, the full suite at batch completion, and CI
  on every push and PR.

## 2. Test layers

| Layer | Scope | Tools | Status |
|---|---|---|---|
| Unit: ML library | WOE, IV, scorecard points, CV protocol, calibration controls, PSI, capacity metrics | pytest | **Exists** |
| Unit: domain | Decision engine rules, bands, queue selection, override rules, state machines | pytest, Hypothesis | Planned |
| Data validation | Serving feature contract (types, nullability, unknown and leakage fields, ranges), point-in-time scan, feature-cache key, grain | pytest (contract in plain pandas, ADR-016) | **Exists** for the serving contract and point-in-time scan (Batch 1); source-table schemas and batch files planned |
| Model validation | Bundle integrity and refusal cases, training-serving parity, scoring contract, end-to-end training on synthetic data, determinism across two runs; promotion gate checks | pytest | **Exists** (Batch 1) except promotion gate checks |
| Calibration | Positive and negative controls, holdout tripwire, method rule | pytest | **Exists** |
| Integration | Services with real PostgreSQL: transactions, constraints, insert-only rules, separation of duties | pytest, Testcontainers | Planned |
| API contract | OpenAPI snapshot diff; schema fuzzing | Schemathesis | Planned |
| Security | AuthN/AuthZ matrix per endpoint, input limits, log redaction, dependency and secret scans | pytest, pip-audit, npm audit, gitleaks | Planned |
| Frontend component | Forms, tables, explanation rendering, role-based visibility | Vitest, Testing Library | Planned |
| End-to-end | Analyst submits, assessment shown, reviewer decides, audit visible | Playwright against docker compose | Planned |
| Performance | Single-score latency, batch throughput (NFR-3 targets) | pytest-benchmark, Locust | Planned |

## 3. Critical test cases

**Decision engine**
- Determinism: the same input and policy give identical output (property test).
- Bands: boundary values at each `pd_max` land in the documented band.
- A `DECLINE` recommendation is never final without a reviewer, whatever the
  policy contents (no automated adverse decisions).
- Reason-code mapping: every selectable scorecard feature has a code; no
  protected or excluded attribute is selectable; the same input gives the same
  codes.
- The challenger can trigger referral only through the disagreement rule.
- Queue: never more than K open cases per period. Mandatory referrals ordered
  first. Overflow produces a capacity exception, not an approval.
- Replay of a stored outcome reproduces it exactly.

**Scoring and training-serving consistency**
- Serving-path PD equals training-pipeline PD for every holdout row
  (tolerance 1e-9). Scorecard points match exactly. Run by every training
  run (`serving_parity.json`); in the test suite on synthetic data, and on
  the real data when the owner runs training locally.
- Partial-input rows score without error and carry completeness warnings.
- A tampered bundle (hash mismatch) or a library-version mismatch is refused.
- The feature builder does not mutate its input.

**Governance and audit**
- Policy and model approval by the author is refused.
- Every state-changing endpoint writes exactly one audit event, in the same
  transaction.
- Insert-only tables reject `UPDATE` and `DELETE` from the application role.

**Privacy**
- The input contract rejects direct identifiers and `gender`.
- Reason codes never contain protected attributes. One shared exclusion list
  is tested in every reason-code path.
- Logs contain no request bodies or feature values.

## 4. Coverage and gates

| Gate | Threshold |
|---|---|
| Backend and ML line coverage | ≥ 80% for new code (existing `ml/src/` coverage is measured and raised gradually) |
| Lint and types | ruff, mypy (strict for new modules), eslint, `tsc --noEmit` |
| Contract | No unversioned breaking OpenAPI change |
| Security | No high or critical known vulnerabilities in pinned dependencies; no secrets detected |

## 5. CI pipeline (target)

1. Lint and type-check (Python, TypeScript).
2. Unit tests (ML, domain), with coverage.
3. Integration tests with a PostgreSQL service container.
4. OpenAPI snapshot diff and Schemathesis run.
5. Frontend unit tests and build.
6. Docker image build; Playwright E2E on the compose stack (main branch and
   release tags).
7. Dependency and secret scanning.
