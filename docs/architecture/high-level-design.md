# High-level design

Status: Phase 0 design. Describes the planned system. Nothing here is
implemented except the offline modelling pipeline
([current-state-assessment.md](current-state-assessment.md)).

## 1. System context

```mermaid
flowchart LR
    analyst([Credit analyst])
    reviewer([Credit reviewer])
    riskmgr([Risk manager])
    governance([Model risk / governance])
    admin([Administrator])

    subgraph CRI[CreditRisk Intelligence]
        web[Web application]
        api[Platform API]
    end

    kaggle[(Home Credit dataset<br/>local copy, user-downloaded)]
    training[Offline training pipeline]

    analyst --> web
    reviewer --> web
    riskmgr --> web
    governance --> web
    admin --> web
    web --> api
    kaggle --> training
    training -- model bundle --> api
```

External dependencies are deliberately few: the dataset (downloaded by the
user under Kaggle's rules, never shipped) and the container runtime. There are
no calls to credit bureaus, payment systems or language-model APIs. Credit
history enters as a pre-aggregated snapshot attached to an application,
standing in for a bureau pull.

## 2. Architectural style

A **modular monolith**: one backend deployable, one frontend, one database,
plus an offline training pipeline that produces versioned model bundles.

Why not microservices: a single team, one database, no independent scaling
or release cadence between modules, and strong consistency needs between
prediction, decision and audit records. Module boundaries are enforced in
code (import rules, separate packages) so a module could be extracted later if
a real need appears.

## 3. High-level architecture

```mermaid
flowchart TB
    subgraph Client
        spa[React SPA<br/>TypeScript, Vite, TanStack Query]
    end

    subgraph Backend[FastAPI backend - modular monolith]
        http[HTTP layer<br/>routers, auth, validation, problem+json]
        app[Application services<br/>use-case orchestration, transactions]
        subgraph Domain[Domain modules]
            intake[Intake]
            scoring[Scoring]
            explain[Explanation]
            decision[Decision engine]
            review[Review workflow]
            portfolio[Portfolio analytics]
            monitoring[Monitoring]
            registry[Model registry]
            audit[Audit]
            identity[Identity and access]
        end
        repo[Repository layer<br/>SQLAlchemy]
        worker[Job worker<br/>same codebase, separate process]
    end

    subgraph ML[ML core library - shared]
        features[Feature contract and builder]
        bundle[Model bundle loader]
        calib[Calibration]
    end

    db[(PostgreSQL)]
    store[(Model bundle store<br/>filesystem volume)]
    train[Offline training pipeline<br/>CLI]

    spa -->|HTTPS JSON /api/v1| http
    http --> app --> Domain
    Domain --> repo --> db
    worker --> app
    scoring --> ML
    explain --> ML
    train --> ML
    train -->|exports| store
    bundle -->|loads| store
```

### Key flows

- **Online scoring**: application in, feature vector built by the shared
  feature builder, champion and challenger scored, PD calibrated, explanation
  computed, policy evaluated, recommendation stored, case queued if referred.
- **Batch scoring**: CSV upload validated, job row created, worker scores in
  chunks with a pinned model and policy version, results stored.
- **Review**: reviewer works the capacity-limited queue and records a final
  decision; overrides need a reason.
- **Governance**: training produces a bundle; it is registered as a model
  version; promotion to champion needs approval by a second user.

Sequence diagrams are in [low-level-design.md](low-level-design.md).

## 4. Components

```mermaid
flowchart LR
    subgraph frontend[frontend/]
        pages[Pages: dashboard, applications,<br/>assessment, review workbench,<br/>portfolio, monitoring, governance]
        apiclient[Typed API client<br/>generated from OpenAPI]
    end

    subgraph backend[backend/app/]
        routers[api/v1 routers]
        services[services/]
        modules[modules/: intake, scoring, explanation,<br/>decisioning, review, portfolio,<br/>monitoring, registry, audit, identity]
        persistence[persistence/: models, repositories, migrations]
        jobs[jobs/: worker, batch scoring, monitoring snapshots]
    end

    subgraph ml[ml/ - creditrisk_ml package]
        data[data: aggregation, offline feature build]
        feat[features: contract, builder, glossary]
        woe[woe: scorecard]
        models[models: XGBoost, CV]
        cal[calibration]
        evalm[evaluation: metrics, PSI, capacity]
        bundle[bundle: export, load, verify]
        training[training: pipeline CLI]
    end

    pages --> apiclient --> routers --> services --> modules --> persistence
    jobs --> services
    modules --> feat
    modules --> bundle
    modules --> evalm
    training --> data --> feat
    training --> woe
    training --> models
    training --> cal
    training --> bundle
```

| Component | Responsibility | Depends on |
|---|---|---|
| `ml/src/creditrisk_ml` | Everything model-related, shared by training and serving: features, contract, bundles, scoring (implemented in Phase 1 Batch 1) | numpy, pandas, scikit-learn, xgboost |
| Intake | Input contract, validation, completeness, applicants and applications | ML feature contract |
| Scoring | Load bundles, build features, score, calibrate | ML core, registry |
| Explanation | Scorecard points, tree contributions, reason codes | ML core |
| Decision engine | Pure, deterministic policy evaluation, risk bands, queue priority | Nothing outside its module (inputs are plain values) |
| Review | Queue, claims, final decisions, overrides | Decision engine outputs |
| Portfolio | Aggregations over assessments and decisions | Persistence |
| Monitoring | Drift, PSI, delayed-label performance | ML evaluation functions |
| Registry | Model versions, roles, promotion | Bundle store |
| Audit | Append-only event log | Persistence |
| Identity | Users, roles, tokens, permission checks | Persistence |

Rule: domain modules never import FastAPI or SQLAlchemy session objects.
The decision engine imports nothing from scoring; it receives a PD and
attributes as plain values. This is what makes policies replayable and
testable without a model.

## 5. Repository layout (target)

```
credit-risk-intelligence/
├── ml/                     # creditrisk_ml package, training CLI `creditrisk-train`
│   ├── src/creditrisk_ml/
│   ├── tests/
│   └── pyproject.toml
├── backend/                # FastAPI app, Alembic migrations, tests
├── frontend/               # React + TypeScript + Vite
├── deploy/                 # docker compose, Prometheus/Grafana config (R2)
├── docs/
└── .github/workflows/
```

Today `ml/` holds the installable package in a src layout
(`ml/src/creditrisk_ml`), `tests/` and the pinned requirements. The move
happened in Phase 1 Batch 1. `ml/credit_risk_model.py` was removed rather
than kept as a compatibility entry point (ADR-002 implementation note); the
existing tests pass with only their imports changed.

## 6. Technology decisions

Candidates were judged against actual requirements. "Deferred" means there is
no requirement for it in the MVP; the simpler option is stated.

| Technology | Decision | Justification |
|---|---|---|
| FastAPI, Pydantic v2 | **Adopt (MVP)** | Typed request validation and generated OpenAPI contracts |
| SQLAlchemy 2 + Alembic | **Adopt (MVP)** | Repository layer and versioned migrations |
| PostgreSQL | **Adopt (MVP)** | Transactional integrity across prediction, decision and audit records; JSONB for versioned payloads |
| React, TypeScript, Vite, Tailwind, shadcn/ui, TanStack Query/Table, Recharts, React Hook Form, Zod | **Adopt (MVP)** | Target stack. Zod schemas mirror the OpenAPI contract |
| scikit-learn, XGBoost | **Keep** | WOE + logistic scorecard (interpretable champion baseline) and XGBoost (nonlinear challenger) |
| LightGBM | **Optional, evidence-dependent** | A second gradient-boosted tree library largely duplicates XGBoost's role. Evaluated only if a question remains open, adopted only if the same protocol shows a material gain. No gain is assumed |
| SHAP | **Adopt for XGBoost explanations** | Challenger SHAP values are computed at serving time by XGBoost's native tree SHAP (`pred_contribs`), without the `shap` runtime dependency; the `shap` library is used offline. Scorecard explanations use points, not SHAP |
| Pandera | **Adopt (Phase 1)** | DataFrame validation for training input and batch-scoring files; Pydantic covers single API requests |
| MLflow | **Not adopted without a demonstrated requirement** | MVP needs version traceability, which a hashed bundle plus a `model_versions` table provides. MLflow adds experiment tracking and comparison, which becomes useful once retraining and challenger experiments run regularly |
| DuckDB | **Not adopted without a demonstrated requirement** | Pandas with chunked reads handles the offline build today; portfolio analytics run on PostgreSQL at this scale. Reconsider if the offline build becomes memory-bound |
| Airflow | **Not adopted without a demonstrated requirement** | Scheduled work (batch jobs, monitoring snapshots) is a handful of jobs run by the backend's worker process. Airflow's scheduler, webserver and metadata DB are not justified |
| Job queue (Celery/Redis) | **Not adopted** | Jobs are claimed from a PostgreSQL table with `SELECT … FOR UPDATE SKIP LOCKED`; no second datastore needed |
| Prometheus, Grafana | **R2** | MVP exposes `/metrics` and structured logs; the Prometheus and Grafana containers are added with monitoring work |
| Docker Compose | **Adopt (MVP)** | Local reproducible stack |
| Kubernetes, Kafka, feature store | **Not adopted** | No requirement. The feature contract plus stored feature vectors provide training-serving consistency at this scale |

Decision records: [decisions.md](decisions.md).
