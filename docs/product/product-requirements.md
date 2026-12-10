# Product requirements

Status: Phase 0 design baseline. Requirements describe planned behaviour;
none of the platform capabilities below are implemented yet. The existing
modelling pipeline is described in
[current-state-assessment.md](../architecture/current-state-assessment.md).

## 1. Product statement

**CreditRisk Intelligence** is an explainable credit scoring and decision
intelligence platform. It shows how a lender could estimate an applicant's
probability of default (PD), explain it, apply a versioned and auditable
decision policy, and route the riskiest applications to a manual-review team
with limited capacity, while tracking model quality and decision history.

It is a **portfolio simulation** built on the public Home Credit Default Risk
dataset and synthetic applicants. It is not an operational banking system, has
not been deployed at any financial institution, and its outputs are not credit
decisions about real people.

### Guiding principles

1. **Models estimate, policies recommend, people retain authority.** Models
   output a calibrated PD. A deterministic, versioned policy turns that PD into
   a recommendation. No adverse credit decision is automated: reviewers make
   the final call on every referred case and every decline recommendation.
2. **No LLM in the decision path.** No language model approves, declines,
   scores or explains a decision.
3. **Every decision can be reproduced** from stored inputs, the model
   version and the policy version.
4. **Claims match evidence.** Every metric shown is labelled as measured,
   estimated or assumed.

## 2. Users and roles

| Role | Goal | Key capabilities |
|---|---|---|
| Credit analyst | Submit and score applications, read assessments | Applicant/application management, scoring, explanations |
| Credit reviewer | Work the manual-review queue | Review workbench, final decision, override with reason |
| Credit risk manager | Own decision policy and capacity | Policy drafting and simulation, portfolio analytics |
| Model risk / governance | Approve model and policy versions, monitor | Model registry, monitoring, audit trail, approvals |
| Administrator | Manage users and roles | User and role administration |

Separation of duties: the author of a policy or model version cannot approve
it. A reviewer cannot review a case they submitted.

## 3. Functional requirements

Priority: **MVP** (first usable release), **R2** (subsequent release),
**Future** (extension, not committed).

### FR-1 Applicant and application management

| ID | Requirement | Priority |
|---|---|---|
| FR-1.1 | Create and retrieve applicants with a pseudonymous reference; no national ID, phone or email fields | MVP |
| FR-1.2 | Submit a loan application: product, requested amount, annuity, goods price and the applicant-declared attributes in the input contract | MVP |
| FR-1.3 | Attach a credit-history snapshot (pre-aggregated history with an `as_of` time) to an application | MVP |
| FR-1.4 | Validate input against the versioned input contract; reject unknown fields and out-of-range values with field-level errors | MVP |
| FR-1.5 | Record data completeness per application; flag thin-file and reduced-data cases | MVP |
| FR-1.6 | List and filter applications by status, risk band, date and recommendation | MVP |
| FR-1.7 | Load synthetic demo applicants; optionally import holdout rows from the user's own local copy of the dataset (never shipped) | MVP |

### FR-2 Individual risk scoring

| ID | Requirement | Priority |
|---|---|---|
| FR-2.1 | Score an application with the champion model (initially the WOE + logistic scorecard), returning raw score, calibrated PD and the model version | MVP |
| FR-2.2 | Score with the challenger model (XGBoost) in shadow mode; the result is stored and shown as evidence. It never sets the recommendation and can only trigger a referral to human review through a policy rule | MVP |
| FR-2.3 | Return the scorecard integer score and its per-feature points | MVP |
| FR-2.4 | Persist the exact feature vector used, with its contract version and hash | MVP |
| FR-2.5 | Refuse to score when the input contract or model bundle version is incompatible | MVP |
| FR-2.6 | What-if scoring of an edited copy of an application without creating a decision | R2 |

### FR-3 Batch scoring

| ID | Requirement | Priority |
|---|---|---|
| FR-3.1 | Upload a CSV of applications; validate the whole file and report row-level errors | MVP |
| FR-3.2 | Score valid rows asynchronously as a job pinned to one model version and one policy version | MVP |
| FR-3.3 | Track job status, row counts and failures; download results | MVP |
| FR-3.4 | Rescore a historical cohort with a challenger or candidate model for comparison | R2 |

### FR-4 Risk segmentation

| ID | Requirement | Priority |
|---|---|---|
| FR-4.1 | Assign a risk band from calibrated PD using cut points defined in the decision policy, not in the model | MVP |
| FR-4.2 | Report the applicant's PD percentile against the model's reference distribution | MVP |
| FR-4.3 | Segment views by data availability, age band, income band and contract type | R2 |

### FR-5 Explainability

| ID | Requirement | Priority |
|---|---|---|
| FR-5.1 | Scorecard points breakdown that a reviewer can add up by hand to the total score | MVP |
| FR-5.2 | SHAP contributions for the XGBoost challenger, labelled as explaining the challenger's raw output, not the calibrated PD or the decision | MVP |
| FR-5.3 | Deterministic adverse-action reason codes from a validated, versioned scorecard-factor mapping, with stable codes and fixed plain-language text; protected attributes never appear; no LLM involvement | MVP |
| FR-5.4 | The rule trace that produced the recommendation | MVP |
| FR-5.5 | Model card per model version: data, method, metrics, calibration, limitations | MVP |

### FR-6 Decision policy management

| ID | Requirement | Priority |
|---|---|---|
| FR-6.1 | Define a policy: risk-band cut points, approve/refer/decline thresholds, mandatory-referral rules, review capacity, prioritisation rule | MVP |
| FR-6.2 | Policies are immutable versions with a lifecycle: draft, approved, active, retired | MVP |
| FR-6.3 | Exactly one active policy per product at a time; activation requires approval by a different user | MVP |
| FR-6.4 | Policy declares the PD contract it requires and is refused for incompatible model versions | MVP |
| FR-6.5 | Simulate a draft policy on historical assessments: approval, referral and decline rates, capacity load | R2 |

### FR-7 Manual review workflow

| ID | Requirement | Priority |
|---|---|---|
| FR-7.1 | Referred applications enter a queue ordered by the policy's prioritisation rule | MVP |
| FR-7.2 | Capacity-constrained selection: at most K cases per period; overflow is reported as a capacity exception, never silently approved | MVP |
| FR-7.3 | Reviewer claims a case, sees assessment, explanation and rule trace, records a final decision | MVP |
| FR-7.4 | A final decision that differs from the recommendation is an override and requires a reason code and comment | MVP |
| FR-7.5 | No automated adverse decisions: every decline recommendation is decided by a reviewer; policies cannot disable this in the initial platform | MVP |
| FR-7.6 | Escalation to a senior reviewer; SLA timers | R2 |

### FR-8 Portfolio analytics

| ID | Requirement | Priority |
|---|---|---|
| FR-8.1 | Distribution of applications by risk band, recommendation and final decision over time | MVP |
| FR-8.2 | Review-queue load vs capacity, override rate by reviewer and reason | MVP |
| FR-8.3 | Expected default count and rate of the approved book from calibrated PD | R2 |
| FR-8.4 | Illustrative expected loss under an explicitly assumed LGD and EAD = credit amount | R2 |
| FR-8.5 | Capacity analysis: precision, recall and lift at alternative review capacities | R2 |

### FR-9 Model monitoring

| ID | Requirement | Priority |
|---|---|---|
| FR-9.1 | Score distribution and PSI against the model's reference distribution, per model version | R2 |
| FR-9.2 | Feature drift (PSI) for the top features | R2 |
| FR-9.3 | Delayed-label performance: AUC, calibration, precision@K once outcomes are recorded | R2 |
| FR-9.4 | Champion-challenger agreement rate and disagreement-cell default rates | R2 |
| FR-9.5 | Threshold breaches raise visible alerts with the evidence behind them | R2 |

### FR-10 Model registry and governance

| ID | Requirement | Priority |
|---|---|---|
| FR-10.1 | Register a model version from a training run's bundle: artifact hash, data hash, code version, metrics, calibration | MVP |
| FR-10.2 | Roles: candidate, challenger, champion, retired; promotion requires approval by a different user | MVP |
| FR-10.3 | Every prediction references the exact model version | MVP |
| FR-10.4 | Promotion checklist: holdout metrics, calibration flags, fairness findings, parity tests | R2 |

### FR-11 Audit trail

| ID | Requirement | Priority |
|---|---|---|
| FR-11.1 | Append-only audit events for every state change: who, what, when, before/after reference, request ID | MVP |
| FR-11.2 | Decision history per application, including replays | MVP |
| FR-11.3 | Decision replay: recompute a recommendation from the stored feature vector, model version and policy version, and compare it to the original | MVP |
| FR-11.4 | Tamper evidence through a hash chain over audit events | R2 |

### FR-12 Authentication and authorisation

| ID | Requirement | Priority |
|---|---|---|
| FR-12.1 | Username and password login; passwords hashed (argon2id); short-lived access tokens | MVP |
| FR-12.2 | Role-based access control on every endpoint, enforced in the backend | MVP |
| FR-12.3 | Separation-of-duties checks for approvals and reviews | MVP |
| FR-12.4 | External identity provider (OIDC) | Future |

### Future extensions (not committed)

- LGD and EAD models, expected credit loss; a full IFRS 9 implementation is
  out of scope without the necessary methodology and data.
- Reject inference.
- Out-of-time validation, which needs a dataset with application dates.
- Pricing and limit setting.
- Applicant-facing adverse-action notices.

## 4. Non-functional requirements

Targets are design targets to be measured, not measured results.

| ID | Quality | Requirement |
|---|---|---|
| NFR-1 | Reliability | Scoring is deterministic: same input, model version and policy version give the same output. Failed batch rows never block valid rows. Health and readiness endpoints exist |
| NFR-2 | Security | RBAC on every endpoint; no secrets in the repository; dependency and secret scanning in CI; OWASP API Top 10 considered in tests |
| NFR-3 | Performance | Single-application scoring p95 under 300 ms on a developer laptop, excluding network. 10,000-row batch under 2 minutes. Both are targets, measured in Phase 1/3 |
| NFR-4 | Scalability | Stateless API processes; horizontal scaling behind a load balancer is possible without design change. Load beyond a single node is not a goal |
| NFR-5 | Maintainability | Modular monolith with enforced module boundaries; type-checked Python and TypeScript; domain logic independent of HTTP and ORM |
| NFR-6 | Observability | Structured JSON logs with request IDs; RED metrics for the API; scoring latency, model-version usage, PD distribution and decision mix as metrics |
| NFR-7 | Reproducibility | Pinned dependencies; seeded training; model bundles carry data, code and library fingerprints; loading fails on a library mismatch |
| NFR-8 | Explainability | Every recommendation carries points, contributions, reason codes and the rule trace |
| NFR-9 | Auditability | Append-only audit log; immutable prediction, decision and policy records |
| NFR-10 | Portability | `docker compose up` runs the full stack locally; cloud deployment reuses the same images |
| NFR-11 | Privacy | Data minimisation: no direct identifiers collected; protected attributes excluded from models (gender) and from reason codes |
| NFR-12 | Accessibility | Frontend meets WCAG 2.1 AA for contrast and keyboard navigation |

## 5. Release scope summary

| Release | Scope |
|---|---|
| **MVP** | FR-1, FR-2.1–2.5, FR-3.1–3.3, FR-4.1–4.2, FR-5, FR-6.1–6.4, FR-7.1–7.5, FR-8.1–8.2, FR-10.1–10.3, FR-11.1–11.3, FR-12.1–12.3 |
| **R2** | Policy simulation, monitoring and drift, delayed labels, promotion checklist, expected loss under assumptions, capacity analytics, Prometheus/Grafana, audit hash chain |
| **Future** | OIDC, LGD/EAD/ECL, reject inference, out-of-time validation, pricing |

Phase mapping: [scope-and-roadmap.md](scope-and-roadmap.md).
