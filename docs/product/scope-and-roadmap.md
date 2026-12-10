# Scope and roadmap

Status: Phase 0 output. Phase 0 (audit and architecture) is complete when the
owner approves it. No later phase has started.

Each phase is made of substantial batches. Each batch has an objective,
scope, non-scope, acceptance criteria, targeted tests and one completion
review.

## Phase 1 — ML core and platform foundation

### Batch 1: ML core, model bundle and scoring contract

**Objective.** Turn the offline pipeline into a library that can serve
predictions identical to training, and export the first registered model
version.

**Scope.**
- Move `ml/src/` to an installable `ml/creditrisk_ml` package; keep
  `ml/credit_risk_model.py` as a compatibility entry point. Split
  dependencies: core, training, dev.
- Non-mutating feature builder; feature contract file; Pandera schemas for
  source tables, including point-in-time checks.
- Feature cache key includes the data fingerprint and code version.
- Model bundle export and verified loader (hashes, library versions,
  contract).
- `ScoringService` (library, no HTTP): build features, score the scorecard
  champion and the XGBoost challenger, calibrate, explain (scorecard points,
  reason codes from a validated mapping with the shared protected-attribute
  exclusion, challenger SHAP values).
- Monitoring reference distributions from holdout or OOF scores instead of
  in-sample training scores.
- Fix: `except BaseException`, global warning filters.
- CI: add mypy for new modules and a coverage report.

**Non-scope.** HTTP API, database, frontend, new features or model changes,
retuning.

**Acceptance criteria.**
1. All existing tests pass. Their assertions are unchanged except for import
   paths.
2. A full pipeline run with the pinned environment reproduces the run of
   record: holdout AUC 0.7490 / 0.7799 and calibrated ECE 0.0037 / 0.0027, all
   within ±0.0005. The run produces a bundle.
3. Serving-parity test on at least 1,000 holdout rows: calibrated PD equal
   within 1e-9; scorecard points identical. Run locally with recorded output.
4. The bundle loader refuses a modified file and a mismatched library version
   (tests).
5. The feature builder leaves its input unchanged (test). Partial-input rows
   score and report completeness (test).
6. Reason codes never include excluded or protected attributes (test).
7. Point-in-time checks run on the real data, and the counts are recorded.

### Batch 2: Decision engine and backend foundation

**Objective.** A working API that scores, decides, queues and audits, on
PostgreSQL, with authentication.

**Scope.** FastAPI app skeleton, configuration, JSON logging, request IDs,
problem+json errors; SQLAlchemy models and Alembic migrations for the MVP
schema; auth (argon2id, JWT, RBAC, separation of duties); pure decision
engine with policy schema, bands, rules, rule trace and replay; queue
selection with capacity; endpoints for applicants, applications, assessments,
explanations, decisions, replay, policies, models (read and promote), audit;
seed command with synthetic applicants; docker compose with `api`, `worker`,
`postgres`, `migrate`.

**Non-scope.** Frontend, batch scoring, portfolio analytics beyond the
summary, monitoring, cloud.

**Acceptance criteria.** Decision-engine property and boundary tests pass;
queue never exceeds capacity; replay reproduces stored outcomes; RBAC matrix
test covers every route; integration tests on PostgreSQL pass; OpenAPI
snapshot committed; `docker compose up` produces a working API scoring a
synthetic applicant end to end.

## Phase 2 — Review workflow and web application (MVP complete)

- **Batch 3: review workflow and batch scoring.** Review queue, claims,
  decisions and overrides; batch jobs with pinned versions; portfolio summary
  and override analytics.
- **Batch 4: React application.** Dashboard, applications, assessment,
  review workbench, portfolio, governance pages; generated API client;
  component tests; Playwright E2E on the compose stack; README with
  screenshots from synthetic data.

## Phase 3 — Monitoring, governance and model improvement (R2)

- **Batch 5: monitoring and observability.** Snapshot job (PSI, agreement,
  decision mix, delayed-label metrics with a simulated outcome feed),
  monitoring page, Prometheus and Grafana profile, alert rules, audit hash
  chain.
- **Batch 6: model improvement under governance.** Categorical features,
  fairness audit, optional LightGBM evaluation (only if evidence warrants
  it), illustrative expected loss under assumed LGD, policy simulation. Any
  improved model, or a challenger replacing the scorecard champion, goes
  through the reproducible promotion gate.

## Phase 4 — Cloud deployment and public release

Cloud deployment of the same images with managed PostgreSQL, TLS, secret
management and synthetic-only data; release notes; final README and docs
consistency review. Paid resources only with the owner's approval.

## Risks

| Risk | Mitigation |
|---|---|
| Re-running the full pipeline is slow on an 8 GB machine (previous calibration run about 70 min) | Use the verified feature cache; run the full calibration once per batch gate |
| Training-serving skew through the history-snapshot path | Parity test on real rows; contract versioning |
| Scope growth (many candidate technologies) | Adoption only against a stated requirement ([decisions.md](../architecture/decisions.md)) |
| Model artifacts derived from competition data | Publication of bundles is an open decision; local build path always available |
| Repeated use of one holdout for successive model choices | Holdout uses logged; stated in each model report |
