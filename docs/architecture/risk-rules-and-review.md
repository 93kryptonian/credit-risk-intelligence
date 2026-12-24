# Risk rules and the review workflow

Status: revised 2026-12-11 (ADR-017). This document replaces the Phase 0
"decision engine" design, which had a policy approval lifecycle, simulation,
replay and capacity-limited queue selection. Those are deferred
([scope-and-roadmap.md](../product/scope-and-roadmap.md#deferred-work)). Not
implemented; planned for Batch 2.

## 1. Purpose and boundary

The system helps an analyst; it does not decide. From an assessment (the
champion's calibrated PD, the challenger's PD, data completeness) a small set
of **deterministic business rules** produces:

- a **risk band**;
- **review flags**;
- a **system suggestion** (approve, refer or decline), labelled as a
  suggestion;
- a **priority** for the review queue;
- a **rule trace** saying which rules fired and on what inputs.

```
apply_rules(rule_set: RuleSet, inputs: RuleInputs) -> RuleOutcome
```

- A pure function: no I/O, no clock, no randomness, no model calls. The caller
  passes every input.
- It imports nothing from the scoring or explanation modules, so rules are
  tested with hand-written PD values.
- Same rule-set version and same inputs always give the same outcome (a
  property test).
- No application reaches a recommendation without an analyst (FR-5.7). A
  suggestion of *approve* does not approve and a suggestion of *decline* does
  not decline. ADR-007 (no automated adverse decisions) is kept, and in this
  product it is stricter: there are no automated outcomes of any kind.

## 2. Why the rules are separate from the model

| Concern | Belongs to | A change needs |
|---|---|---|
| PD estimate | Model version | Retraining or recalibration and a new bundle |
| Band cut points, suggestion thresholds, flag thresholds, queue ordering | Rule-set version | A new rule-set version, **no retraining** |
| The final recommendation | The analyst | Nothing: it is recorded per application |

Rules consume **calibrated** PD, so "PD of 15% or more" means the same thing
across model versions. A rule set records which PD contract it expects; a
bundle whose output contract differs is refused.

## 3. Rule set

A rule set is a validated document (Pydantic model, stored as JSONB with its
sha256 in the `risk_rule_sets` table). Illustrative values only:

```json
{
  "rule_set_key": "consumer-cash-loan",
  "version": 1,
  "requires": { "pd_contract": "calibrated-pd/1" },
  "risk_bands": [
    { "band": "A", "label": "Very low", "pd_max": 0.03 },
    { "band": "B", "label": "Low",      "pd_max": 0.06 },
    { "band": "C", "label": "Moderate", "pd_max": 0.10 },
    { "band": "D", "label": "Elevated", "pd_max": 0.18 },
    { "band": "E", "label": "High",     "pd_max": 1.00 }
  ],
  "suggestion": { "approve_pd_max": 0.06, "decline_pd_min": 0.18 },
  "review_flags": [
    { "flag": "MODELS_DIFFER",       "when": "band_differs_by_at_least", "value": 2 },
    { "flag": "THIN_FILE",           "when": "history_source_count_eq",  "value": 0 },
    { "flag": "LOW_COMPLETENESS",    "when": "completeness_below",       "value": 0.70 }
  ],
  "queue_order": ["flags_first", "pd_desc", "submitted_at_asc"]
}
```

The thresholds are placeholders, not recommendations. The Phase 0 analysis gave
one illustrative anchor: with an assumed margin of 12% of exposure and an
assumed loss given default of 65%, the break-even PD is about 15.6%, ignoring
funding, operating and capital costs. Actual cut points are a business
choice recorded in the rule set, not a model output.

## 4. Rule evaluation

Per assessment:

1. **Contract check**: the rule set's PD contract matches the model version's.
   A mismatch is an error, not an outcome.
2. **Band**: the first band whose `pd_max` is at or above the champion's PD.
3. **Flags**: each flag rule is evaluated and recorded in the trace, with its
   inputs and result.
4. **Suggestion**: PD at or below `approve_pd_max` suggests *approve*; PD at
   or above `decline_pd_min` suggests *decline*; otherwise *refer*. Any raised
   flag changes a suggestion of *approve* to *refer*. A flag never creates a
   *decline*.
5. **Priority**: the queue order keys applied to the assessment: by default
   applications with flags first, then higher PD, then older submission first.
6. **Output**: band, flags, suggestion, priority key, the full trace, and the
   rule-set version.

The challenger (XGBoost) takes part only through the `MODELS_DIFFER` flag. It
never sets the band or the suggestion, and it cannot produce a *decline*.

## 5. Review queue

The queue is every application in `AWAITING_REVIEW`, ordered by the rule
set's `queue_order`. There is no capacity limit, no held state and no
overflow in this version: the analyst sees the ordering and works from the
top. Capacity-limited selection is deferred; the precision and lift at
capacity analyses in [evaluation-strategy.md](../ml/evaluation-strategy.md)
remain the evidence that ordering by PD helps.

**No bypass (decision D2).** A low-risk application, including one with an
*approve* suggestion, still enters the queue and waits for an analyst. No
rule, flag or configuration produces an outcome without one.

## 6. Application status lifecycle

```mermaid
stateDiagram-v2
    [*] --> Submitted
    Submitted --> Scored: assessment stored
    Submitted --> ScoringFailed: input or model problem
    ScoringFailed --> Submitted: corrected and retried
    Scored --> AwaitingReview: rules applied
    AwaitingReview --> InReview: analyst takes it
    InReview --> AwaitingReview: analyst releases it
    InReview --> RecommendationRecorded: recommendation recorded
    InReview --> InformationRequested: more information requested
    InformationRequested --> Submitted: information added, rescored
    RecommendationRecorded --> [*]
```

Every transition writes a row to the append-only review history with the
user, time and reason. Rescoring after new information creates a new
assessment and supersedes the old one; history keeps both.

## 7. Recommendations and overrides

- The analyst's **recommendation** (approve, decline, request more
  information) is stored separately from the system suggestion. Both are kept.
- A recommendation that departs from the suggestion in direction is an
  **override** and needs a reason code from a controlled list (for example
  `ADDITIONAL_DOCUMENTS_VERIFIED`, `INCOME_UNDERSTATED`, `ANALYST_JUDGEMENT`,
  `DATA_ERROR`) and a written justification.

| System suggestion | Analyst recommends approve | decline | request information |
|---|---|---|---|
| Approve | no override | **override** | no override |
| Refer | analyst judgement | analyst judgement | no override |
| Decline | **override** | no override | no override |

- Overrides feed the portfolio analytics (override rate by reason and
  analyst). They are not an audit alarm: an experienced analyst departing from
  a rule with a reason is the intended use.

## 8. Versioning and traceability

- Rule-set versions are immutable. A change is a new version. Each
  assessment stores the rule-set version and the trace.
- There is no approval lifecycle. A version is created by a seed file or an
  administrator action (mechanism decided in Batch 2) and recorded with who
  and when.
- Recomputing the rules from a stored assessment's inputs must give the stored
  outcome. This is checked by a test, not by a public replay endpoint.
