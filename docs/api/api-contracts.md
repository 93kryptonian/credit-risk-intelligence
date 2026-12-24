# API contracts

Status: revised 2026-12-11 (ADR-017). Candidate endpoints for the backend
planned in Batch 2. The endpoints in the as-built list at the end are
implemented; the FastAPI OpenAPI document (`/api/v1/openapi.json`) is the
authoritative contract and this file is the design input.

## 1. Conventions

| Topic | Rule |
|---|---|
| Base path | `/api/v1` |
| Versioning | Major version in the path. Additive changes (new optional fields, new endpoints) stay in v1. Removals or semantic changes need v2 |
| Format | JSON, `snake_case`, UTF-8. Timestamps RFC 3339 UTC. IDs are UUIDv7; applications also have a short human reference (for example `APP-000123`) |
| Money | `{ "amount": "250000.00", "currency": "CU" }`. Decimal string; neutral currency label because the dataset states no currency |
| Probabilities | Decimal numbers in [0, 1], 6 decimal places |
| Auth | `Authorization: Bearer <access token>`. Every endpoint except health and login requires it |
| Pagination | Cursor-based: `?limit=50&cursor=…`, response `next_cursor` |
| Correlation | `X-Request-ID` accepted or generated; echoed in responses and logs |
| Errors | RFC 9457 problem+json with a stable `code` and a message the UI can show ([low-level-design.md](../architecture/low-level-design.md#5-error-model)) |

## 2. Endpoint catalogue

Roles: **AN** analyst, **AD** administrator (can also do everything an analyst
can).

| Method and path | Purpose | Roles |
|---|---|---|
| `POST /auth/token` | Log in, get an access token | public |
| `GET /me` | Current user and role | all |
| `POST /applicants` · `GET /applicants/{id}` | Create and read an applicant | AN |
| `POST /applications` | Submit an application: core fields plus a `history_profile_key`, or the full contract with an explicit history snapshot | AN |
| `GET /demo/history-profiles` | List the demonstration credit-history profiles for the application form (label, plain description, key) | AN |
| `GET /applications` | Search, filter, sort (reference, status, risk band, flag, date range, analyst) | AN |
| `GET /applications/{id}` | Application detail with the current assessment summary | AN |
| `POST /applications/{id}/assessments` | Score, explain, apply the rules; returns the existing assessment if nothing changed | AN |
| `GET /applications/{id}/assessments` | Assessment history | AN |
| `GET /assessments/{id}` | One assessment with model results and rule trace | AN |
| `GET /assessments/{id}/explanation` | Explanations and reason codes | AN |
| `GET /review-queue` | Applications awaiting review, in priority order | AN |
| `POST /applications/{id}/take` · `/release` | Take or release an application | AN |
| `POST /applications/{id}/notes` | Add a note | AN |
| `POST /applications/{id}/recommendations` | Record a recommendation, with a justification when it departs from the suggestion | AN |
| `GET /applications/{id}/history` | Review history | AN |
| `GET /dashboard/summary` | Volume, waiting applications, risk distribution, indicators | AN |
| `GET /portfolio/risk-distribution` · `/trends` · `/segments` · `/overrides` | Portfolio analytics | AN |
| `GET /models` · `GET /models/{id}` | Model information: purpose, method, offline metrics, limitations, identity | AN |
| `POST /models` | Register a bundle as a model version with its trusted digest; set its role | AD |
| `GET /rule-sets` · `POST /rule-sets` · `POST /rule-sets/{id}/activate` | Risk rule sets: read, create a version, activate | AD (read: AN) |
| `GET /users` · `POST /users` | User administration | AD |
| `GET /health/live` · `/health/ready` | Liveness and readiness | public |

Deferred, and absent from this catalogue: batch jobs, policy lifecycle and
simulation, decision replay, model promotion and approval, monitoring, audit
event queries ([scope-and-roadmap.md](../product/scope-and-roadmap.md#deferred-work)).

## 3. Key contracts

Illustrative. Field names for the application attributes follow the feature
contract; their API aliases are fixed in Batch 2.

### Submit an application: `POST /applications`

Two request shapes are accepted (decision D4). The **form shape** is what the
analyst application sends: core fields an analyst knows, plus a
`history_profile_key` from `GET /demo/history-profiles`. The service copies the
profile's aggregates into the application's history snapshot with `source`
`demo_profile:<key>`. Analysts never supply the 186 raw model features. The
**full-contract shape** below is for integrations and tests. Supplying both
`history_profile_key` and `history_snapshot` is a `422`.

```json
{
  "applicant_id": "0192f5c4-7d1e-7a10-9c3e-5b1f0e2a9a01",
  "product": "CASH_LOAN",
  "requested": {
    "credit_amount": { "amount": "450000.00", "currency": "CU" },
    "annuity": { "amount": "24700.00", "currency": "CU" },
    "goods_price": { "amount": "405000.00", "currency": "CU" }
  },
  "attributes": { "income_total": "180000.00", "family_members": 3 },
  "history_profile_key": "clean_record"
}
```

Full-contract shape:

```json
{
  "applicant_id": "0192f5c4-7d1e-7a10-9c3e-5b1f0e2a9a01",
  "product": "CASH_LOAN",
  "submitted_at": "2026-12-10T08:15:00Z",
  "requested": {
    "credit_amount": { "amount": "450000.00", "currency": "CU" },
    "annuity": { "amount": "24700.00", "currency": "CU" },
    "goods_price": { "amount": "405000.00", "currency": "CU" }
  },
  "attributes": {
    "income_total": "180000.00",
    "days_birth": -12000,
    "days_employed": -2100,
    "family_members": 3,
    "external_score_1": null,
    "external_score_2": 0.61,
    "external_score_3": 0.48
  },
  "history_snapshot": {
    "as_of": "2026-12-10T08:00:00Z",
    "source": "synthetic",
    "aggregates": { "buro_active_count": 2, "ins_late_rate": 0.04, "prev_refused_rate": 0.25 }
  }
}
```

Validation: unknown keys are rejected; types and ranges come from the
contract; `history_snapshot.as_of` is no later than `submitted_at`; nulls are
allowed for inputs that may be missing. The contract has no name, national ID,
phone, email, address or gender field.

Response `201`: the application ID and reference, status `SUBMITTED`,
`completeness` (0–1) and `warnings` (for example `LITTLE_HISTORY`).
A contract violation returns `422` with field-level errors.

### Assess: `POST /applications/{id}/assessments`

Response `201` for a new assessment, `200` with the existing one when inputs,
model versions and rule set are unchanged (abridged):

```json
{
  "assessment_id": "0192f5c4-8a20-7c55-8e1b-2f0a6d3c4b12",
  "application_status": "AWAITING_REVIEW",
  "feature_contract_version": "1.0.0",
  "champion": {
    "model": "scorecard-calibrated@1.0.0",
    "pd": 0.081234,
    "score": 581,
    "population_note": "Calibrated on historically approved loans only."
  },
  "challenger": { "model": "xgb-calibrated@1.0.0", "pd": 0.094410 },
  "risk_band": "C",
  "review_flags": [],
  "system_suggestion": "REFER",
  "priority_key": "…",
  "data_completeness": 0.86,
  "rule_set": "consumer-cash-loan@1",
  "rule_trace": [
    { "rule": "MODELS_DIFFER", "inputs": { "band_gap": 0 }, "fired": false },
    { "rule": "SUGGESTION_BETWEEN_THRESHOLDS", "inputs": { "pd": 0.081234 }, "fired": true }
  ],
  "links": { "explanation": "/api/v1/assessments/0192f5c4-8a20-7c55-8e1b-2f0a6d3c4b12/explanation" }
}
```

`system_suggestion` is a suggestion only. No field in any response states an
approval or a decline made by the system.

### Explanation: `GET /assessments/{id}/explanation`

Both models return the same structure. Every explanation states what it
explains and in which unit. Calibration is not part of an explanation: the
calibrated PD is a separate field and contributions do not add up to it.

```json
{
  "explanations": [
    {
      "role": "champion",
      "model": "scorecard-calibrated@1.0.0",
      "method": "scorecard_points",
      "output_space": "scorecard score",
      "unit": "points versus a typical applicant",
      "direction_rule": "Positive points lower the estimated risk.",
      "baseline": 590,
      "explained_output": 581,
      "reconstruction_error": 0,
      "contributions": [
        { "feature": "EXT_SOURCE_MEAN", "label": "Average external credit score",
          "value": 0.52, "amount": -14, "direction": "raises_risk", "reason_eligible": true },
        { "feature": "INS_LATE_RATE", "label": "Share of instalments paid late",
          "value": 0.04, "amount": 8, "direction": "lowers_risk", "reason_eligible": true },
        { "feature": "AGE_YEARS", "label": "Age",
          "value": 32.9, "amount": -3, "direction": "raises_risk", "reason_eligible": false }
      ]
    },
    {
      "role": "challenger",
      "model": "xgb-calibrated@1.0.0",
      "method": "tree_shap",
      "output_space": "model raw output before calibration",
      "unit": "log-odds",
      "direction_rule": "Positive contributions raise the estimated risk.",
      "baseline": -2.41,
      "explained_output": -2.26,
      "reconstruction_error": 1.2e-7,
      "contributions": [
        { "feature": "EXT_SOURCE_MEAN", "label": "Average external credit score",
          "value": 0.52, "amount": 0.212, "direction": "raises_risk", "reason_eligible": true }
      ]
    }
  ],
  "reason_codes": {
    "catalog_version": "1.0.0",
    "source_model": "scorecard-calibrated@1.0.0",
    "codes": [
      { "code": "R03", "text": "Average external credit score is in a higher-risk band.",
        "sources": [ { "feature": "EXT_SOURCE_MEAN", "amount": -14 } ] }
    ]
  }
}
```

All numbers above are illustrative, and the contribution lists are abridged:
the full list adds up to `explained_output - baseline`. The `AGE_YEARS` row shows the
behaviour for a barred attribute (decision D3): its points stay in the
complete breakdown, with `reason_eligible: false`, and it is never a reason
code. The client marks such rows "Not used as a reason". The explanation describes the model, not causes in the
applicant's life.

### Record a recommendation: `POST /applications/{id}/recommendations`

```json
{ "assessment_id": "0192f5c4-8a20-7c55-8e1b-2f0a6d3c4b12",
  "recommendation": "APPROVE",
  "override_reason_code": "ADDITIONAL_DOCUMENTS_VERIFIED",
  "justification": "Income verified from payslips.",
  "notes": "Called employer to confirm start date." }
```

`recommendation` is `APPROVE`, `DECLINE` or `REQUEST_INFORMATION`.
`override_reason_code` and `justification` are required when the
recommendation departs from the suggestion in direction
([risk-rules-and-review.md](../architecture/risk-rules-and-review.md#7-recommendations-and-overrides));
otherwise `422 OVERRIDE_JUSTIFICATION_REQUIRED`. If `assessment_id` is no
longer current, `409` with a message asking the analyst to review the newer
assessment. If the application is not held by the caller, `409
INVALID_STATUS_TRANSITION`.

## 4. Contract testing

- The OpenAPI document is generated in CI and compared with a committed
  snapshot; a breaking change fails the build unless the version changes.
- Frontend types and the API client are generated from the same document.
- Route-level access tests cover every endpoint for each role.

## 5. As built

All paths are under `/api/v1`. Errors are `application/problem+json` with a
stable `code`, a `detail` and, for validation, an `errors` list of
`{field, message}`.

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/token`, `GET /me` |
| Reference | `GET /demo/history-profiles`, `GET /override-reasons` |
| Applications | `POST /applications`, `GET /applications` (`q`, `status`, `risk_band`, `flagged`, `assigned_to_me`, `sort`, `direction`, `limit`, `offset`), `GET /applications/{id}`, `PUT /applications/{id}/details`, `GET /applicants/{id}` |
| Assessments | `POST` and `GET /applications/{id}/assessments`, `GET /assessments/{id}`, `GET /assessments/{id}/explanation` |
| Review | `POST /applications/{id}/take`, `/release`, `/notes`, `/recommendations`, `GET /applications/{id}/history`, `GET /review-queue` |
| Analytics | `GET /dashboard/summary`, `/portfolio/summary`, `/portfolio/risk-distribution`, `/portfolio/trends`, `/portfolio/segments`, `/portfolio/overrides` |
| Administration | `GET /models`, `GET /models/{id}`, `POST /models`, `GET`/`POST /rule-sets`, `POST /rule-sets/{id}/activate`, `GET`/`POST /users` |
| Health | `GET /health/live`, `GET /health/ready` |

Roles: analysts create, take, note and recommend; administrators have read
access to cases and manage users, models and rule sets. A recommendation that
departs from an approve or decline suggestion needs `override_reason_code` and
a `justification` of at least 10 characters (`OVERRIDE_JUSTIFICATION_REQUIRED`).
