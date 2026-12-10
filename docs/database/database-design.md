# Database design

Status: Phase 0 design: initial PostgreSQL schema. No migrations exist.
Alembic migrations in Phase 1 implement this design and may refine it; this
file is updated alongside.

## 1. Principles

- The operational database holds **operational records only**. Kaggle source
  tables are not loaded into it.
- **Insert-only** for predictions, feature vectors, assessments, decision
  outcomes, review decisions, policy versions and audit events. Corrections
  are new rows referencing old ones. Enforced by application code and by
  revoking `UPDATE`/`DELETE` on these tables from the application role.
- **Versioned payloads** in JSONB carry a schema or contract version column.
- **Data minimisation**: no names, national IDs, phone numbers, emails or
  addresses. Applicants have a pseudonymous `external_ref`.
- UUIDv7 primary keys (time-ordered). `timestamptz` everywhere.

## 2. ERD

```mermaid
erDiagram
    USERS ||--o{ AUDIT_EVENTS : performs
    APPLICANTS ||--o{ LOAN_APPLICATIONS : submits
    LOAN_APPLICATIONS ||--|| CREDIT_HISTORY_SNAPSHOTS : has
    LOAN_APPLICATIONS ||--o{ FEATURE_VECTORS : "computed for"
    FEATURE_VECTORS ||--o{ PREDICTIONS : scored
    MODEL_VERSIONS ||--o{ PREDICTIONS : produced
    PREDICTIONS ||--o| EXPLANATIONS : explained_by
    LOAN_APPLICATIONS ||--o{ RISK_ASSESSMENTS : assessed
    RISK_ASSESSMENTS }o--|| PREDICTIONS : "champion prediction"
    RISK_ASSESSMENTS }o--o| PREDICTIONS : "challenger prediction"
    RISK_ASSESSMENTS ||--o{ DECISION_OUTCOMES : decided
    DECISION_POLICIES ||--o{ DECISION_OUTCOMES : applied
    DECISION_OUTCOMES ||--o| REVIEW_CASES : routes
    REVIEW_CASES ||--o{ REVIEW_DECISIONS : resolved
    USERS ||--o{ REVIEW_DECISIONS : decides
    BATCH_JOBS ||--o{ RISK_ASSESSMENTS : produced
    LOAN_APPLICATIONS ||--o| LOAN_OUTCOMES : observed
    MODEL_VERSIONS ||--o{ MONITORING_SNAPSHOTS : monitored

    APPLICANTS {
        uuid id PK
        text external_ref UK
        text source
        timestamptz created_at
    }
    LOAN_APPLICATIONS {
        uuid id PK
        uuid applicant_id FK
        text product
        numeric credit_amount
        numeric annuity
        numeric goods_price
        jsonb attributes
        text input_schema_version
        text status
        timestamptz submitted_at
        uuid created_by FK
    }
    CREDIT_HISTORY_SNAPSHOTS {
        uuid id PK
        uuid application_id FK
        timestamptz as_of
        text source
        jsonb aggregates
        text schema_version
    }
    FEATURE_VECTORS {
        uuid id PK
        uuid application_id FK
        text contract_version
        jsonb features
        text feature_hash
        real completeness
        timestamptz computed_at
    }
    MODEL_VERSIONS {
        uuid id PK
        text name
        text version
        text role
        text bundle_uri
        text bundle_sha256
        text contract_version
        text pd_contract
        jsonb metrics
        jsonb metadata
        uuid registered_by FK
        uuid approved_by FK
        timestamptz approved_at
    }
    PREDICTIONS {
        uuid id PK
        uuid feature_vector_id FK
        uuid model_version_id FK
        double raw_score
        double pd
        int scorecard_points
        real latency_ms
        uuid request_id
        timestamptz created_at
    }
    EXPLANATIONS {
        uuid id PK
        uuid prediction_id FK
        text method
        jsonb payload
    }
    RISK_ASSESSMENTS {
        uuid id PK
        uuid application_id FK
        uuid champion_prediction_id FK
        uuid challenger_prediction_id FK
        jsonb warnings
        uuid batch_job_id FK
        timestamptz created_at
    }
    DECISION_POLICIES {
        uuid id PK
        text policy_key
        int version
        text status
        jsonb definition
        text definition_sha256
        uuid created_by FK
        uuid approved_by FK
        timestamptz activated_at
        timestamptz retired_at
    }
    DECISION_OUTCOMES {
        uuid id PK
        uuid assessment_id FK
        uuid policy_id FK
        text recommendation
        text risk_band
        text determining_rule
        jsonb rule_trace
        bool requires_review
        text kind
        uuid replay_of FK
        timestamptz evaluated_at
    }
    REVIEW_CASES {
        uuid id PK
        uuid decision_outcome_id FK
        text status
        text priority_key
        date queue_period
        uuid assigned_to FK
        timestamptz opened_at
    }
    REVIEW_DECISIONS {
        uuid id PK
        uuid review_case_id FK
        uuid reviewer_id FK
        text final_decision
        bool is_override
        text override_reason_code
        text comment
        timestamptz decided_at
    }
    BATCH_JOBS {
        uuid id PK
        text status
        uuid model_version_id FK
        uuid policy_id FK
        int rows_total
        int rows_failed
        jsonb summary
        uuid submitted_by FK
        timestamptz created_at
        timestamptz finished_at
    }
    LOAN_OUTCOMES {
        uuid application_id PK
        bool defaulted
        text source
        timestamptz observed_at
    }
    MONITORING_SNAPSHOTS {
        uuid id PK
        uuid model_version_id FK
        text metric
        date window_start
        date window_end
        double value
        jsonb details
    }
    AUDIT_EVENTS {
        bigint id PK
        timestamptz occurred_at
        uuid actor_id FK
        text action
        text entity_type
        uuid entity_id
        uuid request_id
        jsonb details
        bytea prev_hash
        bytea hash
    }
    USERS {
        uuid id PK
        text username UK
        text password_hash
        text_array roles
        bool active
        timestamptz created_at
    }
```

## 3. Table notes

| Table | Key constraints and indexes | Notes |
|---|---|---|
| `loan_applications` | idx `(status, submitted_at)`; `status` enum check | `attributes` validated against `input_schema_version` before insert |
| `credit_history_snapshots` | unique `application_id`; check `as_of` ≤ application `submitted_at` (enforced in service; trigger optional) | Stand-in for a bureau pull |
| `feature_vectors` | idx `(application_id)`; `feature_hash` | Exactly what the model saw |
| `model_versions` | unique `(name, version)`; partial unique index: one `role = 'champion'` per name | Serving source of truth for bundles |
| `predictions` | idx `(model_version_id, created_at)` | Monitoring reads here |
| `decision_policies` | unique `(policy_key, version)`; partial unique index: one `status = 'ACTIVE'` per key; check `approved_by <> created_by` | `definition_sha256` stored with each outcome via FK |
| `decision_outcomes` | idx `(assessment_id)`; `kind` in (`DECISION`, `REPLAY`, `SIMULATION`) | Replays never replace the original |
| `review_cases` | unique `decision_outcome_id`; idx `(queue_period, status, priority_key)` | Capacity selection operates per `queue_period` |
| `review_decisions` | check: `is_override` implies reason and comment present | Insert-only |
| `loan_outcomes` | `source` in (`simulated_holdout`, …) | Separate table; scoring code has no read access |
| `audit_events` | `bigserial`; idx `(entity_type, entity_id)`, `(occurred_at)` | Hash chain (R2): `hash = sha256(prev_hash ‖ canonical(event))` |

## 4. Initial DDL sketch (illustrative)

```sql
CREATE TYPE recommendation AS ENUM ('APPROVE', 'REFER', 'DECLINE');

CREATE TABLE decision_policies (
    id                uuid PRIMARY KEY,
    policy_key        text NOT NULL,
    version           integer NOT NULL,
    status            text NOT NULL CHECK (status IN ('DRAFT','APPROVED','ACTIVE','RETIRED')),
    definition        jsonb NOT NULL,
    definition_sha256 text NOT NULL,
    created_by        uuid NOT NULL REFERENCES users(id),
    approved_by       uuid REFERENCES users(id),
    activated_at      timestamptz,
    retired_at        timestamptz,
    UNIQUE (policy_key, version),
    CHECK (approved_by IS NULL OR approved_by <> created_by)
);
CREATE UNIQUE INDEX one_active_policy ON decision_policies (policy_key) WHERE status = 'ACTIVE';

CREATE TABLE decision_outcomes (
    id               uuid PRIMARY KEY,
    assessment_id    uuid NOT NULL REFERENCES risk_assessments(id),
    policy_id        uuid NOT NULL REFERENCES decision_policies(id),
    recommendation   recommendation NOT NULL,
    risk_band        text NOT NULL,
    determining_rule text NOT NULL,
    rule_trace       jsonb NOT NULL,
    requires_review  boolean NOT NULL,
    kind             text NOT NULL DEFAULT 'DECISION' CHECK (kind IN ('DECISION','REPLAY','SIMULATION')),
    replay_of        uuid REFERENCES decision_outcomes(id),
    evaluated_at     timestamptz NOT NULL
);
```

The `status` column on `decision_policies` is the one mutable field on a
versioned table. Lifecycle transitions are audited.

## 5. Retention (proposed defaults, to be confirmed)

| Data | Retention | Rationale |
|---|---|---|
| Audit events, decisions, predictions | Life of the deployment | Reproducibility and audit demonstration |
| Synthetic applicants and applications | Life of the deployment | No personal data |
| Imported dataset rows | Deleted on request with a purge command | Respect dataset terms; local use only |
| Batch upload files | Deleted after the job completes; results kept | Minimise stored raw input |

## 6. Analytical access

Portfolio and monitoring queries run on PostgreSQL views and
`monitoring_snapshots`. At the expected scale (tens to hundreds of thousands
of assessments) this needs no separate analytical store. DuckDB is
reconsidered only if measured query times say so.
