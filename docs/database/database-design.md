# Database design

Status: revised 2026-12-11 (ADR-017). A design for the PostgreSQL schema
planned for Batch 2. It is implemented by Alembic migration `0001` (see
"As built" at the end), which refines this design.

The schema supports the actual workflow: applicants and applications, one
current assessment per application with the results of each model, the
analyst's review and its history, and a few reference tables. It is
deliberately small. The Phase 0 design also had policies, decision outcomes,
batch jobs, outcomes and monitoring snapshots, and an audit hash chain; those
belong to deferred work.

## 1. Principles

- The operational database holds **operational records only**. Kaggle source
  tables are not loaded into it.
- **Assessments, recommendations and review events are insert-only.**
  Corrections are new rows that reference old ones. The application role has
  no `UPDATE` or `DELETE` on these tables. The one exception is the
  `is_current` flag on an assessment, flipped in the same transaction that
  inserts its successor.
- **Versioned payloads** (feature vector, explanations, rule trace) are JSONB
  with a version column.
- **Data minimisation**: no names, national IDs, phone numbers, emails or
  addresses. Applicants have a pseudonymous `external_ref`.
- Every recorded action carries a user. Every assessment names the exact model
  versions and rule-set version that produced it.
- UUIDv7 primary keys (time-ordered), `timestamptz` everywhere.

## 2. ERD

```mermaid
erDiagram
    USERS ||--o{ RECOMMENDATIONS : records
    USERS ||--o{ REVIEW_EVENTS : performs
    APPLICANTS ||--o{ LOAN_APPLICATIONS : submits
    LOAN_APPLICATIONS ||--|| CREDIT_HISTORY_SNAPSHOTS : has
    LOAN_APPLICATIONS ||--o{ CREDIT_ASSESSMENTS : assessed
    CREDIT_ASSESSMENTS ||--|{ ASSESSMENT_MODEL_RESULTS : "has one per model"
    MODEL_VERSIONS ||--o{ ASSESSMENT_MODEL_RESULTS : produced
    RISK_RULE_SETS ||--o{ CREDIT_ASSESSMENTS : applied
    CREDIT_ASSESSMENTS ||--o{ RECOMMENDATIONS : "reviewed in"
    OVERRIDE_REASONS ||--o{ RECOMMENDATIONS : justifies
    LOAN_APPLICATIONS ||--o{ REVIEW_EVENTS : history

    USERS {
        uuid id PK
        text username UK
        text password_hash
        text role
        bool active
        timestamptz created_at
    }
    APPLICANTS {
        uuid id PK
        text external_ref UK
        text source
        timestamptz created_at
    }
    LOAN_APPLICATIONS {
        uuid id PK
        text reference UK
        uuid applicant_id FK
        text product
        numeric credit_amount
        numeric annuity
        numeric goods_price
        jsonb attributes
        text input_schema_version
        text status
        uuid assigned_to FK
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
    MODEL_VERSIONS {
        uuid id PK
        text model_id
        text version
        text family
        text role
        text bundle_path
        text manifest_sha256
        text contract_version
        text pd_contract
        jsonb offline_metrics
        timestamptz registered_at
        uuid registered_by FK
    }
    RISK_RULE_SETS {
        uuid id PK
        text rule_set_key
        int version
        jsonb definition
        text definition_sha256
        bool active
        timestamptz created_at
        uuid created_by FK
    }
    CREDIT_ASSESSMENTS {
        uuid id PK
        uuid application_id FK
        text input_hash
        text model_set_hash
        text contract_version
        jsonb feature_vector
        text feature_hash
        real completeness
        jsonb segments
        uuid rule_set_id FK
        text risk_band
        jsonb review_flags
        text system_suggestion
        text priority_key
        jsonb rule_trace
        bool is_current
        uuid superseded_by FK
        uuid request_id
        timestamptz created_at
    }
    ASSESSMENT_MODEL_RESULTS {
        uuid id PK
        uuid assessment_id FK
        uuid model_version_id FK
        text role
        double raw_score
        double pd
        int scorecard_points
        text explanation_method
        jsonb explanation
        text reason_code_catalog_version
        jsonb reason_codes
    }
    RECOMMENDATIONS {
        uuid id PK
        uuid application_id FK
        uuid assessment_id FK
        uuid analyst_id FK
        text recommendation
        text system_suggestion
        bool is_override
        text override_reason_code FK
        text justification
        text notes
        timestamptz recorded_at
    }
    OVERRIDE_REASONS {
        text code PK
        text description
        bool active
    }
    DEMO_HISTORY_PROFILES {
        text profile_key PK
        text label
        text description
        jsonb aggregates
        text schema_version
        bool active
    }
    REVIEW_EVENTS {
        bigint id PK
        uuid application_id FK
        uuid assessment_id FK
        uuid actor_id FK
        text event_type
        uuid recommendation_id FK
        text text
        jsonb details
        uuid request_id
        timestamptz occurred_at
    }
```

## 3. Table notes

| Table | Key constraints and indexes | Notes |
|---|---|---|
| `users` | unique `username`; `role` in (`analyst`, `administrator`) | argon2id hash only |
| `loan_applications` | unique `reference`; idx `(status, submitted_at)`; idx `(assigned_to)`; `status` check | `status` is the one mutable current-state column, always changed together with a `review_events` row. `attributes` is validated against `input_schema_version` before insert |
| `credit_history_snapshots` | unique `application_id`; `as_of` ≤ application `submitted_at` (enforced in the service) | Stand-in for a bureau pull |
| `model_versions` | unique `(model_id, version)`; partial unique indexes: at most one `role = 'champion'` and one `role = 'challenger'` | `manifest_sha256` is the trusted digest the loader verifies against; `bundle_path` is relative to the configured bundle directory. Rows are registered by an administrator action, with no approval workflow. `offline_metrics` copies the bundle's holdout metrics for the model information screen |
| `risk_rule_sets` | unique `(rule_set_key, version)`; partial unique index: one `active` version per key | Versions are immutable; only the `active` flag moves. See [risk-rules-and-review.md](../architecture/risk-rules-and-review.md) |
| `credit_assessments` | **unique `(application_id, input_hash, model_set_hash, rule_set_id)`**; **partial unique index on `(application_id)` where `is_current`**; idx `(risk_band, created_at)` | `input_hash` is the SHA-256 of the validated inputs and the contract version. `model_set_hash` is the SHA-256 of the champion and challenger model-version IDs in use, so a new model version is a new key. `segments` holds the derived groups (information provided, income band, age band, contract type) for analytics |
| `assessment_model_results` | unique `(assessment_id, role)`; idx `(model_version_id)` | One row for the champion and, if configured, one for the challenger. `explanation` and `reason_codes` are stored as computed, with method and catalog versions, so the screen shows exactly what was produced |
| `recommendations` | check: `is_override` implies `override_reason_code` and `justification` are present; idx `(application_id, recorded_at)` | Insert-only. Stores the suggestion at the time, so the override flag stays explainable |
| `override_reasons` | primary key `code` | Small controlled list |
| `demo_history_profiles` | primary key `profile_key`; `schema_version` must equal the contract version the aggregates follow | Reference table of a few **synthetic** credit-history aggregate sets (for example thin file, clean record, recent delinquency, heavy utilisation) seeded with the database. The application form (decision D4) selects one by key. On submission its aggregates are **copied** into the application's `credit_history_snapshots` row with `source = 'demo_profile:<key>'`, so later edits to a profile never change a stored application. No row is derived from competition data. Not linked by foreign key on purpose: the snapshot is a copy |
| `review_events` | `bigserial`; idx `(application_id, occurred_at)` | Insert-only timeline: submitted, scored, scoring failed, taken, released, note added, information requested, recommendation recorded. `details` never holds applicant attribute values |

### How duplicate and inconsistent records are prevented

- Scoring the same application with the same inputs, model versions and rule
  set again finds the existing assessment by the unique key and returns it.
- Changed inputs, or a different model or rule-set version, create a new
  assessment; in one transaction the previous one's `is_current` becomes false
  and `superseded_by` points to the new row.
- If the matching assessment exists but was superseded (inputs changed and
  then changed back), it becomes current again and the other is superseded;
  nothing is inserted twice.
- The partial unique index guarantees at most one current assessment per
  application, even under concurrent requests.
- An assessment is inserted with all its model results in one transaction, so
  there is never an assessment without them.
- A recommendation references the assessment that was current when the analyst
  recorded it. If the assessment has been superseded since, the recommendation
  is rejected with a clear message and the analyst reviews the new one.

## 4. DDL sketch (illustrative)

```sql
CREATE TABLE credit_assessments (
    id                 uuid PRIMARY KEY,
    application_id     uuid NOT NULL REFERENCES loan_applications(id),
    input_hash         text NOT NULL,
    model_set_hash     text NOT NULL,
    contract_version   text NOT NULL,
    feature_vector     jsonb NOT NULL,
    feature_hash       text NOT NULL,
    completeness       real NOT NULL CHECK (completeness BETWEEN 0 AND 1),
    segments           jsonb NOT NULL DEFAULT '{}',
    rule_set_id        uuid NOT NULL REFERENCES risk_rule_sets(id),
    risk_band          text NOT NULL,
    review_flags       jsonb NOT NULL DEFAULT '[]',
    system_suggestion  text NOT NULL CHECK (system_suggestion IN ('APPROVE','REFER','DECLINE')),
    priority_key       text NOT NULL,
    rule_trace         jsonb NOT NULL,
    is_current         boolean NOT NULL DEFAULT true,
    superseded_by      uuid REFERENCES credit_assessments(id),
    request_id         uuid,
    created_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (application_id, input_hash, model_set_hash, rule_set_id)
);
CREATE UNIQUE INDEX one_current_assessment
    ON credit_assessments (application_id) WHERE is_current;

CREATE TABLE recommendations (
    id                   uuid PRIMARY KEY,
    application_id       uuid NOT NULL REFERENCES loan_applications(id),
    assessment_id        uuid NOT NULL REFERENCES credit_assessments(id),
    analyst_id           uuid NOT NULL REFERENCES users(id),
    recommendation       text NOT NULL CHECK (recommendation IN ('APPROVE','DECLINE','REQUEST_INFORMATION')),
    system_suggestion    text NOT NULL,
    is_override          boolean NOT NULL,
    override_reason_code text REFERENCES override_reasons(code),
    justification        text,
    notes                text,
    recorded_at          timestamptz NOT NULL DEFAULT now(),
    CHECK (NOT is_override OR (override_reason_code IS NOT NULL AND justification IS NOT NULL AND length(trim(justification)) > 0))
);
```

## 5. Retention (proposed defaults, to be confirmed)

| Data | Retention | Rationale |
|---|---|---|
| Assessments, recommendations, review events | Life of the deployment | Traceability |
| Synthetic applicants and applications | Life of the deployment | No personal data |
| Imported dataset rows (local use) | Deleted on request with a purge command | Respect the dataset's terms; local use only |

## 6. Analytical access

Dashboard and portfolio queries run on PostgreSQL views over
`credit_assessments`, `recommendations` and `review_events`. At the expected
scale (thousands to hundreds of thousands of assessments) this needs no
separate analytical store. Offline holdout metrics shown on the model
information screen come from `model_versions.offline_metrics`, not from live
queries.

## 7. As built

Tables: `users`, `applicants`, `loan_applications`, `credit_history_snapshots`,
`demo_history_profiles`, `model_versions`, `risk_rule_sets`,
`credit_assessments`, `assessment_model_results`, `override_reasons`,
`recommendations`, `review_events`.

- Reference sequences `applicant_ref_seq` and `application_ref_seq` give the
  pseudonymous references (`APL-…`, `APP-…`). No names, contact details or
  identity numbers are stored.
- **Insert-only** `recommendations`, `review_events` and
  `assessment_model_results`: triggers reject `UPDATE` and `DELETE`.
  `credit_assessments` rejects deletes and allows changes to `is_current` and
  `superseded_by` only.
- **No duplicate assessments**: unique `(application_id, input_hash,
  model_set_hash, rule_set_id)`, plus a partial unique index allowing one
  `is_current` assessment per application. When inputs, models and rules match
  an earlier assessment again, that assessment is made current again.
- Explanations and reason codes are stored as JSONB with the model result, as
  computed at assessment time, including the bundle digest and method versions.
- The migration was verified to upgrade, downgrade and upgrade again.
