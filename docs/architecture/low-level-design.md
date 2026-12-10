# Low-level design

Status: Phase 0 design. Module layout, interfaces and sequences for the MVP.
The backend is not implemented; the ML library interfaces in section 2 are
(Phase 1 Batch 1).

## 1. Backend package layout

```
backend/app/
├── main.py                  # app factory, middleware, router registration
├── config.py                # pydantic-settings; env vars only, no secrets in code
├── api/v1/                  # routers: thin, translate HTTP <-> service calls
│   ├── applicants.py  applications.py  assessments.py  decisions.py
│   ├── review.py  batch.py  policies.py  portfolio.py  models.py
│   ├── monitoring.py  audit.py  auth.py  health.py
├── services/                # use cases; own transactions; emit audit events
├── modules/
│   ├── intake/              # contract validation, completeness
│   ├── scoring/             # ModelRuntime, Scorer
│   ├── explanation/         # points, contributions, reason codes
│   ├── decisioning/         # pure policy engine, queue selection
│   ├── review/              # case state machine
│   ├── portfolio/  monitoring/  registry/  audit/  identity/
├── persistence/
│   ├── orm.py  repositories/  migrations/ (Alembic)
├── jobs/                    # worker loop, batch scoring, monitoring snapshot
└── observability/           # logging config, metrics, request-ID middleware
```

Dependency direction: `api` → `services` → `modules` → (`creditrisk_ml`,
repository interfaces). `persistence` implements the repository interfaces.
`modules/decisioning` has no imports from other modules. Enforced with
`import-linter` contracts in CI.

## 2. Core interfaces

```python
class FeatureBuilder(Protocol):
    contract_version: str
    def build(self, application: ApplicationInput, history: HistorySnapshot) -> FeatureVector: ...

class Scorer(Protocol):
    model_version_id: UUID
    def score(self, features: FeatureVector) -> ModelScore: ...
    # ModelScore: raw_score, pd (calibrated), scorecard_points (scorecard only)

class Explainer(Protocol):
    def explain(self, features: FeatureVector, score: ModelScore) -> Explanation: ...
    # scorecard: points breakdown + validated reason codes; XGBoost: SHAP values

class PolicyEngine(Protocol):
    def evaluate(self, policy: PolicyDefinition, assessment: AssessmentInput) -> DecisionOutcome: ...

class QueueSelector(Protocol):
    def select(self, policy: PolicyDefinition, candidates: Sequence[QueueCandidate],
               already_open: int) -> QueueSelection: ...
```

`ModelRuntime` holds loaded bundles keyed by model version ID. It verifies
the bundle sha256 and library versions on load and swaps atomically on
promotion. Requests in flight keep the runtime they started with.

### Implemented ML library interfaces (Phase 1 Batch 1)

The backend modules above will wrap these; they are the parts that exist.

```python
# creditrisk_ml.contract
class FeatureContract:                       # frozen; serialised as feature_contract.json
    def validate(self, inputs: pd.DataFrame) -> ValidatedInput: ...  # raises InputValidationError
    def build_model_matrix(self, validated: pd.DataFrame) -> pd.DataFrame: ...  # ValidatedInput.frame

# creditrisk_ml.bundle
def load_bundle(path, expected_manifest_sha256: str, *, check_runtime: bool = True) -> ModelBundle: ...
def export_bundle(...) -> ExportedBundle:   # refuses an existing directory

# creditrisk_ml.inference
class PDScorer:
    def __init__(self, bundle: ModelBundle, clock: Callable[[], str] = ...): ...  # ISO-8601 UTC
    def score(self, inputs: pd.DataFrame, request_ids: Sequence[object] | None = None) -> list[ScoreResult]: ...
    def score_one(self, record: Mapping[str, object], request_id: str | None = None) -> ScoreResult: ...
    def score_frame(self, inputs: pd.DataFrame, request_ids: Sequence[object] | None = None) -> pd.DataFrame: ...
```

Mapping to the target interfaces: `FeatureContract.validate` plus
`features.derive_features` is the `FeatureBuilder`; `PDScorer` is the
`Scorer` without explanations. `ModelScore.scorecard_points` is
`ScoreResult.raw_score` for the scorecard family. `Explainer`,
`ModelRuntime` and the registry lookup that supplies the trusted digest are
Batch 2. Errors: `InputValidationError` (field-level list, maps to 422),
`BundleIntegrityError`, `BundleFormatError`, `UnsupportedBundleVersionError`,
`EnvironmentMismatchError`, `ScoringError`; all derive from
`CreditRiskMLError`.

## 3. Online scoring sequence

```mermaid
sequenceDiagram
    autonumber
    actor A as Analyst
    participant UI as React app
    participant API as FastAPI router
    participant S as AssessmentService
    participant I as Intake
    participant F as FeatureBuilder (creditrisk_ml)
    participant R as ModelRuntime
    participant E as Explainer
    participant P as PolicyEngine
    participant Q as Review queue
    participant DB as PostgreSQL

    A->>UI: Submit application
    UI->>API: POST /api/v1/applications/{id}/assessments
    API->>API: authenticate, authorise (analyst), request ID
    API->>S: assess(application_id, actor)
    S->>DB: load application + history snapshot, active policy, champion/challenger versions
    S->>I: validate contract, check snapshot as_of ≤ submitted_at
    I-->>S: completeness, warnings
    S->>F: build features
    F-->>S: feature vector (+ hash)
    S->>R: score champion, score challenger (shadow)
    R-->>S: raw scores, calibrated PDs, scorecard points
    S->>E: explain
    E-->>S: points, contributions, reason codes
    S->>P: evaluate(policy, assessment input)
    P-->>S: recommendation, band, trace, requires_review
    S->>DB: insert feature_vector, predictions, assessment, decision_outcome, audit_events (one transaction)
    alt requires review
        S->>Q: enqueue case (status QUEUED, priority key)
    end
    S-->>API: assessment + decision outcome
    API-->>UI: 201 Created
    UI-->>A: PD, band, explanation, recommendation
```

Failure handling: a contract violation returns 422 and nothing is persisted
except an audit event. A missing or unverifiable bundle returns 503 with
`MODEL_UNAVAILABLE`. A failure after scoring rolls back the whole
transaction, so there is never a prediction without its decision record.

## 4. Batch scoring sequence

```mermaid
sequenceDiagram
    autonumber
    actor A as Analyst
    participant API as FastAPI
    participant J as BatchService
    participant DB as PostgreSQL
    participant W as Worker process
    participant S as AssessmentService

    A->>API: POST /api/v1/batch-jobs (CSV, Idempotency-Key)
    API->>J: create job
    J->>J: validate file schema (Pandera), size and row limits
    J->>DB: insert batch_job (PENDING, pinned model + policy versions), staged rows
    API-->>A: 202 Accepted, job id
    loop until no pending jobs
        W->>DB: claim job (FOR UPDATE SKIP LOCKED)
        loop chunks of N rows
            W->>S: assess rows with pinned versions
            S->>DB: insert results per row (valid) / row errors (invalid)
            W->>DB: update progress
        end
        W->>DB: mark COMPLETED or FAILED, summary
    end
    A->>API: GET /api/v1/batch-jobs/{id}
    A->>API: GET /api/v1/batch-jobs/{id}/results
```

Batch jobs use the same `AssessmentService` as online scoring, with model and
policy versions pinned at submission so a promotion mid-job cannot mix
versions. Batch-scored referrals enter the same capacity-limited queue.

## 5. Review workflow

- `GET /review-queue` returns `OPEN` cases for the current period, ordered by
  priority.
- Claiming a case is an atomic `QUEUED/OPEN → IN_REVIEW` transition with
  `assigned_to`. A second claim gets 409.
- The decision endpoint validates the override rule (reason required if the
  final decision differs from the recommendation) and separation of duties.
  It writes `review_decisions` and an audit event in one transaction.

## 6. Error model

All errors use RFC 9457 `application/problem+json` with a stable `code`:

| HTTP | `code` examples |
|---|---|
| 400 | `MALFORMED_REQUEST` |
| 401 / 403 | `UNAUTHENTICATED`, `FORBIDDEN`, `SEPARATION_OF_DUTIES` |
| 404 | `NOT_FOUND` |
| 409 | `CASE_ALREADY_CLAIMED`, `POLICY_NOT_DRAFT`, `IDEMPOTENCY_CONFLICT` |
| 422 | `CONTRACT_VIOLATION` (with field errors), `SNAPSHOT_AFTER_SUBMISSION`, `POLICY_MODEL_INCOMPATIBLE` |
| 503 | `MODEL_UNAVAILABLE` |

Error responses never include stack traces or applicant attributes.

## 7. Configuration

`pydantic-settings` reads environment variables (`CRI_DATABASE_URL`,
`CRI_BUNDLE_DIR`, `CRI_JWT_SECRET`, `CRI_LOG_LEVEL`, …). `.env.example`
documents them with placeholder values. Startup fails if a required secret
is missing or still set to a placeholder outside `development`.

## 8. Frontend structure

```
frontend/src/
├── api/            # OpenAPI-generated types + TanStack Query hooks
├── features/
│   ├── dashboard/  applications/  assessment/  review/
│   ├── portfolio/  monitoring/  governance/  auth/
├── components/ui/  # shadcn/ui
├── lib/            # zod schemas, formatting (PD, money with neutral currency label)
└── routes/
```

| Page | Content |
|---|---|
| Dashboard | Queue load vs capacity, recommendation mix, capacity exceptions, model and policy in force |
| Applications | Table (TanStack Table), filters, new-application form (React Hook Form + Zod) |
| Assessment | PD with band and population caveat, scorecard points, contributions, reason codes, rule trace, challenger evidence |
| Review workbench | Queue, claim, decide, override reason |
| Portfolio | Band distribution, decisions over time, override analytics (Recharts) |
| Monitoring (R2) | PSI, agreement, delayed-label metrics |
| Governance | Model versions, model cards, policy versions, approvals, audit log |

The UI hides actions the user's role cannot perform, but authorisation is
enforced only by the backend.
