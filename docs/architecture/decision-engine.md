# Decision engine

Status: Phase 0 design. Not implemented. Existing analysis functions
(`capacity_analysis`, `compare_model_agreement`) provide the evidence the
design builds on.

## 1. Purpose and boundary

The decision engine turns a **risk assessment** (calibrated PD, scorecard
score, challenger PD, data completeness, application attributes) into a
**recommendation** (`APPROVE`, `REFER`, `DECLINE`) with a risk band, a queue
priority and a rule trace.

It is a pure, deterministic function:

```
evaluate(policy: PolicyDefinition, assessment: AssessmentInput) -> DecisionOutcome
```

- No I/O, no clock, no randomness, no model calls. The caller supplies every
  input, including the evaluation timestamp.
- Imports nothing from the scoring module. Policies can be tested with
  hand-written PD values and replayed without loading a model.
- Same policy version and same input always give the same output (property
  test).

## 2. Why policy is separate from the model

| Concern | Belongs to | Changes require |
|---|---|---|
| PD estimate | Model version | Retraining or recalibration, then governance promotion |
| Risk-band cut points, approve/decline thresholds | Policy version | A new policy version and approval; **no retraining** |
| Review capacity, prioritisation | Policy version | A new policy version |
| Mandatory referral rules (disagreement, thin file, data completeness) | Policy version | A new policy version |

Policies consume **calibrated** PD, so a threshold such as "PD ≥ 15%" means
the same thing across model versions. A policy declares the PD contract it
needs. Promoting a model whose output contract differs is refused until a
compatible policy is approved.

## 3. Policy definition

A policy is a validated document (Pydantic model, stored as JSONB with its
sha256). Example, with illustrative values only:

```json
{
  "policy_key": "consumer-cash-loan",
  "version": 3,
  "requires": { "pd_contract": "calibrated-pd/1", "canonical_model_role": "champion" },
  "risk_bands": [
    { "band": "A", "pd_max": 0.03 },
    { "band": "B", "pd_max": 0.06 },
    { "band": "C", "pd_max": 0.10 },
    { "band": "D", "pd_max": 0.18 },
    { "band": "E", "pd_max": 1.00 }
  ],
  "thresholds": { "approve_pd_max": 0.06, "decline_pd_min": 0.18 },
  "mandatory_referral": [
    { "rule": "MODEL_DISAGREEMENT", "when": "band_differs_by_at_least", "value": 2 },
    { "rule": "THIN_FILE", "when": "history_source_count_eq", "value": 0 },
    { "rule": "LOW_COMPLETENESS", "when": "completeness_below", "value": 0.70 }
  ],
  "capacity": { "unit": "per_day", "max_cases": 120 },
  "prioritisation": ["mandatory_first", "pd_desc", "submitted_at_asc"],
  "overflow": "HOLD_NEXT_PERIOD"
}
```

The thresholds above are placeholders. The existing design analysis gives one
illustrative anchor: with a margin of 12% of exposure and an assumed LGD of
65%, break-even PD is about 15.6%. That ignores funding, operating and capital
costs. Actual cut points are a risk-manager decision recorded in the policy,
not a model output.

## 4. Evaluation algorithm

Per application:

1. **Contract check**: the policy's PD contract matches the assessment's
   model version. Mismatch is an error, not a recommendation.
2. **Band**: first band whose `pd_max` ≥ champion PD.
3. **Rule evaluation**, in a fixed order, each recorded in the trace with
   inputs and result:
   1. Hard data rules (contract invalid, snapshot after submission) give
      `REFER` with reason `DATA_INVALID`, or the request is refused.
   2. Mandatory referral rules.
   3. Threshold rules: PD ≥ `decline_pd_min` gives `DECLINE`;
      PD ≤ `approve_pd_max` gives `APPROVE`; otherwise `REFER`.
4. If the result is `DECLINE`, the case is always routed to review with
   recommendation `DECLINE`. The platform makes no automated adverse
   decisions. This is not a policy setting and cannot be disabled in the
   initial platform (ADR-007).
5. Output: recommendation, band, the rule that determined it, the full trace,
   a `requires_review` flag and a priority key.

The champion is initially the scorecard and the challenger is XGBoost
(ADR-004). The challenger can only trigger a referral through a disagreement
rule. It never sets the band or the threshold outcome, and it can never
produce an adverse outcome.

## 5. Capacity-constrained queue (top-K)

Review capacity is a hard limit per period. Selection runs when cases are
queued and at each period boundary:

1. Candidates: all cases with `requires_review = true` and status `QUEUED`.
2. Order by the policy's prioritisation keys. Default: mandatory referrals
   first, then descending champion PD, then submission time.
3. The first K become `OPEN` for the period. The rest are `HELD` and carry
   over to the next period.
4. If mandatory referrals alone exceed K, a **capacity exception** is
   recorded and shown on the dashboard. Held cases are never auto-approved.

Precision@K and lift@K at the configured capacity are the metrics that show
whether the ordering helps ([evaluation-strategy.md](../ml/evaluation-strategy.md)).

## 6. Decision workflow

```mermaid
stateDiagram-v2
    [*] --> Submitted
    Submitted --> Scored: features built, champion + challenger scored
    Submitted --> Rejected_Input: contract validation failed
    Scored --> Recommended: policy evaluated
    Recommended --> Approved_Auto: APPROVE and no review required
    Recommended --> Queued: REFER, or DECLINE needing review
    Queued --> Open: selected within capacity
    Queued --> Held: over capacity
    Held --> Queued: next period
    Open --> InReview: reviewer claims
    InReview --> Decided: final decision recorded
    InReview --> Escalated: senior review (R2)
    Escalated --> Decided
    Decided --> [*]
    Approved_Auto --> [*]
    Rejected_Input --> [*]
```

## 7. Human overrides

- The reviewer's **final decision** is stored separately from the engine's
  recommendation. Both are kept.
- A final decision that differs from the recommendation is an override. It
  needs a reason code from a controlled list (for example
  `ADDITIONAL_DOCUMENTS_VERIFIED`, `INCOME_UNDERSTATED`, `POLICY_EXCEPTION`,
  `DATA_ERROR`) and a free-text comment.
- Overrides are audit events and feed portfolio analytics (override rate by
  reason, reviewer and band) and monitoring (outcomes of overridden cases).

## 8. Versioning and audit

- Policy versions are immutable. Editing creates a new draft.
- Lifecycle: `DRAFT` → `APPROVED` (by a different user) → `ACTIVE` →
  `RETIRED`. One active version per policy key. Activation is atomic and
  audited.
- Every decision outcome stores the policy version ID, the policy sha256, the
  model version IDs, the input snapshot used and the rule trace.

## 9. Replay

`POST /decisions/{id}/replay` re-runs `evaluate` with the stored policy
version and assessment input and compares the result field by field with the
stored outcome. Uses:

- **Integrity check**: an identical result is expected. A difference
  indicates a code regression and is reported.
- **What-if** (R2): evaluate a stored assessment under a *different* policy
  version to show what would have changed. Recorded as a simulation, never as
  a decision.

Replay does not re-score the model by default. Re-scoring from the stored
feature vector is a separate check of model determinism.
