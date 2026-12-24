# Low-level design

Status: revised 2026-12-11 (ADR-017). The ML library interfaces in section 2
are implemented (Batch 1). Everything else is a plan for Batch 2 (backend)
and Batch 3 (frontend), to be refined when implemented.

## 1. Backend package layout (planned, Batch 2)

```
backend/app/
├── main.py                  # app factory, middleware, router registration
├── config.py                # pydantic-settings; env vars only, no secrets in code
├── api/v1/                  # routers: thin, translate HTTP <-> service calls
│   ├── auth.py  applicants.py  applications.py  assessments.py
│   ├── review.py  portfolio.py  models.py  health.py
├── services/                # use cases; own transactions
├── modules/
│   ├── intake/              # contract validation, completeness
│   ├── scoring/             # model runtime: verified bundles, both scorers
│   ├── explanation/         # adapts creditrisk_ml explanations for storage and API
│   ├── rules/               # pure risk rules
│   ├── review/              # status lifecycle, queue ordering, overrides
│   ├── portfolio/  models/  identity/
├── persistence/
│   ├── orm.py  repositories/  migrations/ (Alembic)
└── observability/           # logging config, request-ID middleware
```

Dependency direction: `api` → `services` → `modules` → (`creditrisk_ml`,
repository interfaces). `persistence` implements the repository interfaces.
`modules/rules` imports nothing from other modules. A small test checks these
import rules; a dedicated tool is not needed at this size.

There is no worker process: assessment is a synchronous request, and no
feature in the four-batch plan needs background jobs.

## 2. Core interfaces

### Implemented ML library interfaces (Batch 1)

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

`FeatureContract.validate` plus `features.derive_features` is the feature
builder; `PDScorer` returns a calibrated PD with model and contract identity.
Errors: `InputValidationError` (field-level list, maps to a 422 response),
`BundleIntegrityError`, `BundleFormatError`, `UnsupportedBundleVersionError`,
`EnvironmentMismatchError`, `ScoringError`; all derive from
`CreditRiskMLError`.

### Planned explanation interface (Batch 2, in `creditrisk_ml`)

One result type for both model families. Consumers do not need to know
whether it came from the scorecard's points or from tree SHAP. The shape below
is the design intent and is finalised in Batch 2.

```python
@dataclass(frozen=True)
class Contribution:
    feature: str                 # contract feature id
    label: str                   # plain-language label from documented metadata
    value: float | None          # the applicant's value for the feature
    amount: float                # contribution, in the explanation's unit
    direction: Literal["raises_risk", "lowers_risk", "neutral"]
    reason_eligible: bool        # from the eligibility classes; never a free choice. False rows stay in the explanation

@dataclass(frozen=True)
class Explanation:
    model_id: str; model_version: str
    feature_contract_version: str; bundle_manifest_sha256: str
    method: str; method_version: str      # "scorecard_points" | "tree_shap"
    output_space: str                     # what is explained
    unit: str                             # "points" or "log-odds"
    baseline: float
    explained_output: float               # the model output the contributions reconstruct
    contributions: tuple[Contribution, ...]   # stable order
    reconstruction_error: float           # |baseline + sum(contributions) - explained_output|
    explained_at: str

def explain(bundle: ModelBundle, validated_input) -> list[Explanation]: ...
def reason_codes(explanation: Explanation, catalog: ReasonCodeCatalog, *, limit: int) -> list[ReasonCode]: ...
```

Semantics, stated once so they are not repeated per screen:

| Model | Output space explained | Unit | Direction | Reconstruction |
|---|---|---|---|---|
| Scorecard (champion) | The integer scorecard score | Points, measured against a typical applicant | Higher points lower the estimated risk (the calibrator takes the negative of the points). A factor *below* typical raises the estimate | Typical-applicant score plus the per-factor differences equal the score exactly. The underlying identity, base points plus factor points equal the score, was verified in Batch 1's points check |
| XGBoost (challenger) | The model's raw output before calibration | Log-odds | Positive contributions raise the estimated risk | Baseline plus contributions equal the raw output within a documented tolerance (validated in Batch 2) |

The existing reason-code method measures each factor against the median of its
feature's bin points (`points_vs_median`), so the "typical applicant" is the
median-bin applicant, not a population-weighted one. **Batch 2 keeps that
baseline** (owner decision, ADR-017), because the baseline decides which
factors count as costing points. A different baseline would be a separate,
documented change.

Calibration is **not** part of either explanation. The calibrator is
nonlinear, so contributions do not add up to the calibrated PD; the PD is
shown separately, and no document or screen implies otherwise. An explanation
describes the model, not causes in the applicant's life.

Reason codes come from the scorecard's contributions (ADR-013), through a
versioned catalog:

1. Take contributions with direction `raises_risk` and `reason_eligible`.
2. Map each feature to a catalog code. Several features may map to one code
   (for example the two age features, or the external-score aggregates); a
   code appears once, with the combined contribution.
3. Rank codes by contribution size (for the scorecard, the largest shortfall
   against a typical applicant first); tie-break by catalog order, so output
   is fully deterministic.
4. Return the first `limit` (configurable).
5. Each code carries its source features and contributions, for traceability.

Eligibility is an explicit class per feature: *eligible*, *barred-protected*
or *barred-pending*, with aliases and derived features listed. A feature
without an entry is barred-pending
([product-requirements.md](../product/product-requirements.md#6-protected-attributes-and-explanation-eligibility)).
Barred features are excluded in step 1 only. They remain in
`Explanation.contributions` with `reason_eligible = false`, so the complete
breakdown still adds up to the score and the influence of a barred feature is
never concealed. The classes are configuration read by the explanation layer;
they do not change the model. No LLM is involved in any step.

### Planned backend interfaces (Batch 2)

```python
class ModelRuntime:
    """Loads bundles through model references; verifies the trusted digest and library versions."""
    def champion(self) -> LoadedModel: ...
    def challenger(self) -> LoadedModel | None: ...

def apply_rules(rule_set: RuleSet, inputs: RuleInputs) -> RuleOutcome: ...   # pure

class AssessmentService:
    def assess(self, application_id: UUID, actor: User) -> Assessment: ...
```

## 3. Assessment sequence (planned)

```mermaid
sequenceDiagram
    autonumber
    actor A as Analyst
    participant UI as React app
    participant API as FastAPI router
    participant S as AssessmentService
    participant I as Intake
    participant R as ModelRuntime (creditrisk_ml)
    participant X as Explanations (creditrisk_ml)
    participant U as Risk rules
    participant DB as PostgreSQL

    A->>UI: Submit application, or press Assess
    UI->>API: POST /api/v1/applications/{id}/assessments
    API->>API: authenticate, authorise, request ID
    API->>S: assess(application_id, actor)
    S->>DB: load application, history snapshot, rule set, model references
    S->>I: validate against the feature contract, snapshot as_of <= submitted_at
    I-->>S: completeness, warnings
    S->>DB: existing current assessment with same input hash and model versions?
    alt already assessed
        S-->>API: existing assessment
    else new
        S->>R: score champion and challenger
        R-->>S: calibrated PDs, scorecard score
        S->>X: explain both, reason codes
        X-->>S: explanations, reason codes
        S->>U: apply rules
        U-->>S: band, flags, suggestion, priority, trace
        S->>DB: insert assessment (supersede previous), set status AWAITING_REVIEW, history event
    end
    S-->>API: assessment
    API-->>UI: 201 Created or 200 OK
```

Failure handling: a contract violation returns 422 with field errors and the
application keeps its status. A missing or unverifiable bundle returns 503
`MODEL_UNAVAILABLE` and the application shows *scoring failed*. A failure after
scoring rolls the transaction back, so there is never an assessment without
its history event.

## 4. Review workflow (planned)

- `GET /review-queue` returns applications in `AWAITING_REVIEW`, ordered by the
  rule set's `queue_order`.
- Taking an application is an atomic `AWAITING_REVIEW → IN_REVIEW` transition
  that records the analyst. A second analyst gets 409. Releasing reverses it.
- Recording a recommendation validates the override rule (reason and
  justification required when the recommendation departs from the suggestion)
  and writes the recommendation and the history event in one transaction.
- Review history is append-only; corrections are new events.

## 5. Error model

All errors use RFC 9457 `application/problem+json` with a stable `code`, and
messages the frontend can show without translation:

| HTTP | `code` examples |
|---|---|
| 400 | `MALFORMED_REQUEST` |
| 401 / 403 | `UNAUTHENTICATED`, `FORBIDDEN` |
| 404 | `NOT_FOUND` |
| 409 | `APPLICATION_ALREADY_TAKEN`, `INVALID_STATUS_TRANSITION` |
| 422 | `CONTRACT_VIOLATION` (with field errors), `SNAPSHOT_AFTER_SUBMISSION`, `OVERRIDE_JUSTIFICATION_REQUIRED` |
| 503 | `MODEL_UNAVAILABLE` |

Error responses never include stack traces or applicant attributes.

## 6. Configuration

`pydantic-settings` reads environment variables (`CRI_DATABASE_URL`,
`CRI_BUNDLE_DIR`, `CRI_JWT_SECRET`, `CRI_LOG_LEVEL`, …). `.env.example`
documents them with placeholder values. Startup fails if a required secret is
missing or still a placeholder outside `development`.

## 7. Frontend structure (planned, Batch 3)

```
frontend/src/
├── api/            # types and client generated from the OpenAPI document
├── features/
│   ├── dashboard/  applications/  assessment/  workbench/
│   ├── portfolio/  models/  auth/
├── components/ui/  # shadcn/ui
├── lib/            # formatting (estimate, money with a neutral currency label), plain-language labels
└── routes/
```

| Area | Content |
|---|---|
| Dashboard | Waiting applications and wait time, recent volume, risk distribution, a few indicators |
| Applications | Search, filter and sort table; new-application form |
| Application detail | Applicant, loan, completeness, risk assessment, history |
| Credit assessment | Estimate, key risk factors, what raises and lowers the estimate, second opinion, caveats |
| Analyst workbench | Queue, take, notes, recommendation, override justification |
| Portfolio | Risk distribution, trends, segments, overrides |
| About the models | Technical detail and offline metrics, per model version |

The UI hides actions the user's role cannot perform, but authorisation is
enforced only by the backend. Screen and wording requirements:
[ux-requirements.md](../product/ux-requirements.md).
