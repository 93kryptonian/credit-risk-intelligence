# Testing strategy

Status: Phase 0 design. The existing suite (93 tests, all passing on
2026-12-10) covers the modelling library. Everything else is planned.

## 1. Principles

- Test behaviour and invariants, not implementation details.
- Tests that guard against leakage measure leakage (for example, noise-label
  AUC) rather than check structure. This is existing practice and is kept.
- No test needs the Kaggle data or network access. Real-data checks are
  separate scripts run during a training run, and their results are recorded.
- Targeted tests while developing, the full suite at batch completion, and CI
  on every push and PR.

## 2. Test layers

| Layer | Scope | Tools | Status |
|---|---|---|---|
| Unit: ML library | WOE, IV, scorecard points, CV protocol, calibration controls, PSI, capacity metrics | pytest | **Exists** (93 tests) |
| Unit: domain | Decision engine rules, bands, queue selection, override rules, state machines | pytest, Hypothesis | Planned |
| Data validation | Source and batch schemas, point-in-time checks, grain | Pandera, pytest | Planned |
| Model validation | Bundle integrity, serving parity, determinism, promotion gate checks | pytest | Planned |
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
- Serving-path PD equals training-pipeline PD for sample holdout rows
  (tolerance 1e-9). Scorecard points match exactly. Run when a bundle is
  built, from the user's local data.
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
