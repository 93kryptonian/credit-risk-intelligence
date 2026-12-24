# High-level design

Status: revised 2026-12-11 for the product-first direction (ADR-017).
Implemented: the ML core (`ml/src/creditrisk_ml`, Phase 1 Batch 1). Planned:
the backend and database (Batch 2), the frontend (Batch 3), integration and
deployment (Batch 4). See [scope-and-roadmap.md](../product/scope-and-roadmap.md).

## 1. System context

```mermaid
flowchart LR
    analyst([Credit analyst])
    admin([Administrator])

    subgraph CRI[CreditRisk Intelligence]
        web[Web application]
        api[Backend API]
    end

    kaggle[(Home Credit dataset<br/>local copy, user-downloaded)]
    training[Offline training pipeline]

    analyst --> web
    admin --> web
    web --> api
    kaggle --> training
    training -- model bundle --> api
```

The application serves one primary user, the credit analyst
([product-requirements.md](../product/product-requirements.md)). External
dependencies are deliberately few: the dataset (downloaded by the user under
Kaggle's rules, never shipped) and the container runtime. There are no calls
to credit bureaus, payment systems or language-model APIs. Credit history
enters as a pre-aggregated snapshot attached to an application, standing in
for a bureau pull.

## 2. Architectural style

A **modular monolith**: one backend deployable, one frontend, one database,
plus an offline training pipeline that produces versioned model bundles.

Why not microservices: one team, one database, no independent scaling or
release cadence between modules, and a need for consistency between an
assessment and its review history. Module boundaries are kept in code so a
module could be extracted later if a real need appeared. No such need is
anticipated.

The ML package stays independent of the application. It knows nothing about
HTTP, the database or users. The backend orchestrates the workflow and calls
the package through stable interfaces.

## 3. Architecture

```mermaid
flowchart TB
    subgraph Client
        spa[React SPA<br/>TypeScript, Vite, Tailwind, shadcn/ui]
    end

    subgraph Backend[FastAPI backend]
        http[HTTP layer<br/>routers, auth, validation, errors]
        app[Application services<br/>use cases, transactions]
        subgraph Domain[Domain modules]
            intake[Intake]
            scoring[Scoring]
            explain[Explanation adapter]
            rules[Risk rules]
            review[Review workflow]
            portfolio[Portfolio analytics]
            models[Model references]
            identity[Identity and access]
        end
        repo[Repository layer<br/>SQLAlchemy]
    end

    subgraph ML[creditrisk_ml - shared library]
        features[Feature contract and derivation]
        bundle[Bundle loader and verifier]
        scorer[PD scorer]
        expl[Explanations and reason codes<br/>Batch 2]
    end

    db[(PostgreSQL)]
    store[(Bundle store<br/>filesystem volume)]
    train[Offline training CLI]

    spa -->|HTTPS JSON /api/v1| http
    http --> app --> Domain
    Domain --> repo --> db
    scoring --> ML
    explain --> ML
    train --> ML
    train -->|exports| store
    bundle -->|loads| store
```

### Key flows

- **Assess an application.** Application and history snapshot validated
  against the feature contract; features derived by the shared code; champion
  and challenger scored; explanations and reason codes produced; risk rules
  applied; an immutable assessment stored; the application moves to
  *awaiting review*.
- **Review.** The analyst opens the queue, takes an application, reads the
  assessment, records a recommendation (with a justification if it departs
  from the suggestion). Every step is appended to the review history.
- **Portfolio.** Aggregations over stored assessments and reviews feed the
  dashboard and the portfolio screens.
- **Models.** Training produces a bundle. An administrator records it as a
  model reference with its trusted manifest digest; the backend loads bundles
  only through that reference.

Sequences are in [low-level-design.md](low-level-design.md).

## 4. Components

| Component | Responsibility | Status |
|---|---|---|
| `ml/src/creditrisk_ml` | Features, training, calibration, bundles, PD scoring, evaluation | **Implemented** (Batch 1) |
| ML explanation layer | One explanation structure for both models, scorecard points, XGBoost tree SHAP, reason-code catalog, eligibility classes | Planned (Batch 2, inside `creditrisk_ml`) |
| Intake | Validation against the feature contract, completeness, applicants and applications | Planned (Batch 2) |
| Scoring | Load verified bundles, score both models, produce explanations | Planned (Batch 2) |
| Risk rules | Pure rules: band, flags, suggestion, priority ([risk-rules-and-review.md](risk-rules-and-review.md)) | Planned (Batch 2) |
| Review workflow | Queue, taking an application, recommendations, overrides, history | Planned (Batch 2) |
| Portfolio analytics | Aggregations for dashboard and portfolio screens | Planned (Batch 2 API, Batch 3 UI) |
| Model references | Which bundles exist, which is primary, their trusted digests | Planned (Batch 2) |
| Identity | Users, two roles, tokens, permission checks | Planned (Batch 2) |
| Frontend | The six analyst-facing areas and the model information area | Planned (Batch 3) |

Rules: domain modules never import FastAPI or SQLAlchemy session objects. The
risk rules import nothing from scoring; they receive plain values. That keeps
them testable without a model.

## 5. Repository layout (target)

```
credit-risk-intelligence/
├── ml/                     # creditrisk_ml package (src layout), training CLI `creditrisk-train`
│   ├── src/creditrisk_ml/
│   ├── tests/
│   └── pyproject.toml
├── backend/                # FastAPI app, Alembic migrations, tests (Batch 2)
├── frontend/               # React + TypeScript + Vite (Batch 3)
├── deploy/                 # Docker Compose (Batch 4)
├── docs/
└── .github/workflows/
```

Today only `ml/`, `docs/` and `.github/` exist. `ml/` holds the installable
package and its 222 tests.

## 6. Technology decisions

Technology serves the product requirements. Each row is adopted only where a
requirement needs it.

| Technology | Decision | Justification |
|---|---|---|
| Python, scikit-learn, XGBoost | **Keep** | WOE + logistic scorecard (interpretable champion) and XGBoost (nonlinear challenger) |
| FastAPI, Pydantic v2 | **Adopt (Batch 2)** | Typed validation and a generated OpenAPI contract |
| SQLAlchemy 2, Alembic | **Adopt (Batch 2)** | Repository layer and versioned migrations |
| PostgreSQL | **Adopt (Batch 2)** | Relational data with constraints, transactions across assessment and review records, JSONB for versioned payloads |
| React, TypeScript, Vite, Tailwind CSS, shadcn/ui | **Adopt (Batch 3)** | The target frontend stack |
| Data fetching, tables, charts, forms (for example TanStack Query and Table, Recharts, React Hook Form, Zod) | **Chosen in Batch 3** | Selected against what the screens need; not fixed in advance |
| Tree SHAP | **Adopt for the XGBoost explanation** | Computed from the loaded booster with XGBoost's native contributions, so serving needs no `shap` runtime dependency. The `shap` library stays offline. To be validated against the raw model output in Batch 2 |
| Docker Compose | **Adopt (Batch 4)** | Reproducible local stack |
| LightGBM | **Optional, evidence-dependent** | Duplicates XGBoost's role; evaluated only if a model question remains open |
| Pandera | **Not adopted** (ADR-016) | The contract is validated in plain pandas inside the ML package |
| MLflow, Airflow, Redis, Celery, Kafka, Kubernetes, DuckDB, feature store | **Not adopted** | No demonstrated requirement. A hashed bundle plus a model reference table covers version traceability; one synchronous request scores one application |
| Prometheus, Grafana | **Deferred** | Basic structured logs and a health endpoint are enough for the product; reconsider with live traffic |

Decision records: [decisions.md](decisions.md).
