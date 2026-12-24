# Product requirements

Status: product-first direction accepted 2026-12-11, with decisions D1–D6
([ADR-017](../architecture/decisions.md#adr-017-product-first-direction-and-four-batch-roadmap)).
The initial feature classification in [section 6](#6-protected-attributes-and-explanation-eligibility)
is awaiting the owner's review. Requirements describe planned behaviour. Only the ML core (Phase 1 Batch 1:
installable package, shared feature derivation, verified model bundles,
PD scoring) exists; every other capability below is planned. Delivery order
is in [scope-and-roadmap.md](scope-and-roadmap.md). Screen and wording
requirements are in [ux-requirements.md](ux-requirements.md).

## 1. Product statement

**CreditRisk Intelligence** is a credit-analysis application for credit
analysts. It helps an analyst review a loan application, see the estimated
probability of default (PD), understand why the model produces that estimate,
decide what to look at first, record a recommendation with notes, and see how
the portfolio as a whole looks.

It is a classical ML-powered business application: a web frontend, a backend,
a database and two established scoring models, built so that someone who is
not a data scientist can use it. The engineering exists to serve that
product, not to be the showcase.

It is a **portfolio project** built on the public Home Credit Default Risk
dataset and synthetic applicants. It is not an operational banking system, has
not been deployed at any financial institution, and its outputs are not credit
decisions about real people.

**It is not validated for real lending decisions.** The models were trained
on a public competition dataset. No validation on a real lending population,
no out-of-time test, no fairness audit and no regulatory review has been
done, and none should be assumed. The application must not be presented or
used as a basis for lending decisions.

### Guiding principles

1. **Analyst first.** Screens, words and workflows are designed for a credit
   analyst, not an ML engineer. Technical model detail lives in a model
   information area.
2. **Models estimate, analysts recommend.** The models output an estimated PD.
   Deterministic business rules turn it into a risk band, review flags and a
   priority. The system never approves or declines an application: every
   application waits for an analyst's recorded recommendation, and an analyst
   can depart from the system's suggestion by giving a justification.
3. **Faithful, deterministic explanations.** Explanations come from the model
   that produced the number, not from a second model or a language model.
   Reason codes are rule-based and never include barred attributes (age and its aliases, and others listed in section 6). Barred attributes that influence the model stay visible in the full explanation.
4. **Traceable history.** Every assessment, note, recommendation and override
   is stored with who, when, which model version and which rule version.
5. **Claims match evidence.** Every metric shown is labelled as measured
   offline, estimated or assumed. Nothing is presented as production
   performance or business impact.

## 2. Users and roles

| Role | Goal | Capabilities |
|---|---|---|
| **Credit analyst** (primary user) | Review applications and record recommendations | Everything in the analyst workflow: applications, assessments, explanations, review queue, recommendations, portfolio views |
| **Administrator** | Keep the application running | User accounts, risk-rule versions, which model versions are in use. Can read everything the analyst can |

The Phase 0 design had five roles (analyst, reviewer, risk manager, model
governance, administrator) with approval workflows and separation of duties.
Those are deferred: with one product persona they add process, not analyst
value. If the application later serves several teams, they can be reintroduced
without changing the data model ([ADR-017](../architecture/decisions.md#adr-017-product-first-direction-and-four-batch-roadmap)).

## 3. Primary analyst workflows

| # | Workflow | What the analyst does | What the system provides |
|---|---|---|---|
| W1 | **Triage the queue** | Opens the review queue at the start of work and picks the next application | Applications awaiting review ordered by priority, with risk band, review flags and waiting time |
| W2 | **Understand an application** | Opens an application | Applicant and loan details, data completeness, estimated chance of default in plain language, risk band |
| W3 | **Understand the risk** | Reads why the estimate is what it is | Factors that raise and lower the estimate, reason codes, the second-opinion model's view, caveats |
| W4 | **Record a recommendation** | Takes the application, writes notes, records approve, decline or request more information | Recommendation form; a justification is required when the recommendation departs from the system's suggestion |
| W5 | **Revisit history** | Checks what happened to an application earlier | Assessment history, notes, recommendations, overrides, with user and time |
| W6 | **Watch the portfolio** | Looks at volumes, risk mix and trends | Dashboard and portfolio analytics |

## 4. Functional requirements

Delivery: **B2** backend and database, **B3** frontend, **B4** integration and
polish ([roadmap](scope-and-roadmap.md)). "API" means the backend capability;
the screen follows in B3. Items under *Deferred* are not planned for the four
batches.

### FR-1 Applicants and applications

| ID | Requirement | Delivery |
|---|---|---|
| FR-1.1 | Create and retrieve applicants with a pseudonymous reference; no names, national ID, phone, email or address fields | B2 |
| FR-1.2 | Submit a loan application through a **simple form of core fields** (product, requested amount, annuity, goods price, income, employment, housing and the other applicant-declared attributes an analyst would know). Analysts never enter the 186 raw model features. The API also accepts the full input contract for integration | B2 API, B3 form |
| FR-1.3 | Attach a credit-history snapshot (pre-aggregated history with an `as_of` time, no later than the submission time). In the application the snapshot is **linked from a demonstration history profile** chosen on the form, or supplied in full through the API. Copied values are stored with the application and their source is recorded | B2 |
| FR-1.4 | Validate input against the versioned input contract; reject unknown fields and invalid values with field-level errors the UI can show in plain language | B2, B3 |
| FR-1.5 | Record data completeness per application and flag thin-file cases | B2 |
| FR-1.6 | Search, filter and sort applications by reference, status, risk band, date, amount and analyst | B2 API, B3 UI |
| FR-1.7 | Application detail: applicant, loan, completeness, current assessment, review history | B2 API, B3 UI |
| FR-1.8 | Demo data: a small synthetic seed and the demonstration history profiles for development (B2), realistic synthetic demonstration data (B4). Optional local import of the user's own holdout rows, which are never shipped. No competition rows or model bundles trained on them are published (D5) | B2, B4 |

### FR-2 Scoring

| ID | Requirement | Delivery |
|---|---|---|
| FR-2.1 | Score an application with the champion model (initially the WOE + logistic scorecard): calibrated PD, score and model version | B2 |
| FR-2.2 | Score with the challenger (XGBoost) as a second opinion; stored and shown, never sets the suggestion by itself, and can only raise a review flag | B2 |
| FR-2.3 | Persist an immutable assessment with the exact feature vector (contract version and hash), PDs, and the identity of each model (id, version, manifest digest) | B2 |
| FR-2.4 | Refuse to score when the input or the model bundle is incompatible, with an error that says what is wrong | B2 |
| FR-2.5 | No duplicate or inconsistent scoring records: scoring the same application, inputs and model versions again returns the existing assessment; changed inputs or models create a new assessment and mark the old one superseded; exactly one assessment is current per application | B2 |

### FR-3 Explainability

| ID | Requirement | Delivery |
|---|---|---|
| FR-3.1 | Scorecard contribution breakdown: points per factor that add up to the score | B2 |
| FR-3.2 | XGBoost explanation: tree SHAP contributions, labelled as explaining the challenger's raw output, not the calibrated PD | B2 |
| FR-3.3 | One explanation structure for both models: what is explained, the unit, the baseline, a contribution per factor with direction (raises or lowers the estimate), and a check that contributions reconstruct the explained output | B2 |
| FR-3.4 | Deterministic reason codes: a versioned catalog maps scorecard factors to stable codes and fixed neutral text; selection depends only on the record's contributions and a defined ranking and tie-break rule | B2 |
| FR-3.5 | Barred attributes never appear in reason-code output, directly or through an alias or derived feature. Their contribution stays in the complete explanation, labelled as not used as a reason. Unclassified features default to barred-pending until classified ([section 6](#6-protected-attributes-and-explanation-eligibility)) | B2 |
| FR-3.6 | Plain-language factor labels and explanation visuals in the analyst UI, covering every factor with barred ones marked "Not used as a reason"; raw technical values only in the model information area | B3 |
| FR-3.7 | Model information per model version: purpose, data, method, offline holdout metrics with intervals, calibration flags, limitations (including that the scorecard uses age and age-derived features and that the models are not validated for real lending) | B2 API, B3 UI |

### FR-4 Risk rules and prioritisation

| ID | Requirement | Delivery |
|---|---|---|
| FR-4.1 | Assign a risk band from the champion's calibrated PD using cut points in a versioned rule set, not in the model | B2 |
| FR-4.2 | Review flags: thin file, low data completeness, champion and challenger disagreeing by at least two bands | B2 |
| FR-4.3 | A system suggestion (approve, refer, decline) and a priority score from deterministic rules. The suggestion is labelled as a suggestion and decides nothing | B2 |
| FR-4.4 | Store the rule-set version and the rule trace (which rules fired, on what inputs) with each assessment | B2 |
| FR-4.5 | Rule sets are versioned records; a change creates a new version. There is no approval or simulation workflow | B2 |

### FR-5 Credit review workflow

| ID | Requirement | Delivery |
|---|---|---|
| FR-5.1 | Review queue: applications awaiting review, ordered by priority, filterable by band and flag | B2 API, B3 UI |
| FR-5.2 | An analyst takes an application; only one analyst holds it at a time; taking and releasing are recorded | B2 |
| FR-5.3 | The analyst records a recommendation (approve, decline, request more information) and notes | B2 |
| FR-5.4 | A recommendation that departs from the system suggestion in direction is an **override** and requires a reason code and a written justification | B2 |
| FR-5.5 | Review history is append-only: status changes, notes, recommendations and overrides, each with user, time, assessment and model and rule-set versions | B2 |
| FR-5.6 | Application status lifecycle: submitted, scored, awaiting review, in review, recommendation recorded, or information requested; scoring failures are visible | B2 |
| FR-5.7 | No automated outcomes and **no queue bypass** (D2): every submitted application enters the analyst review workflow, and none reaches a recommended state without an analyst, whatever its risk | B2 |

Override rule (exact table fixed in B2): the system suggestion is approve,
refer or decline. A recommendation of decline against a suggestion of
approve, or approve against decline, is an override. Any recommendation
against a *refer* suggestion is the analyst's judgement and is not an
override. Requesting more information is never an override.

### FR-6 Dashboard and portfolio analytics

| ID | Requirement | Delivery |
|---|---|---|
| FR-6.1 | Dashboard: application volume, applications awaiting review and how long they have waited, risk-band distribution, a few portfolio indicators | B2 API, B3 UI |
| FR-6.2 | Portfolio analytics: risk-band distribution, application trend over time, segment analysis (data availability, income band, age band, contract type), recommendation mix, override rate and reasons | B2 API, B3 UI |
| FR-6.3 | Model performance summary where meaningful: the offline holdout metrics stored in the bundle, always labelled as offline evaluation on a historical dataset, never as live performance | B3 |

### FR-7 Authentication and access

| ID | Requirement | Delivery |
|---|---|---|
| FR-7.1 | Username and password login; passwords hashed (argon2id); short-lived access tokens | B2 |
| FR-7.2 | Two roles (analyst, administrator) enforced in the backend on every endpoint | B2 |
| FR-7.3 | Every recorded action is attributed to a user | B2 |

### Deferred (not planned for the four batches)

Batch CSV scoring and background jobs; policy authoring with approval
lifecycle, policy simulation and decision-replay endpoints; capacity-limited
queue selection with held cases; model and policy promotion workflows and
approvals; monitoring (drift, delayed-label performance, alerts, Prometheus
and Grafana); audit hash chain; fairness audit; categorical features;
expected loss under assumed LGD; what-if scoring; OIDC; reject inference;
out-of-time validation; pricing and limits; applicant-facing notices. Several
of these are kept as options in [scope-and-roadmap.md](scope-and-roadmap.md#deferred-work).

## 5. Non-functional requirements

Targets are design targets to be measured, not measured results.

| ID | Quality | Requirement |
|---|---|---|
| NFR-1 | Usability | An analyst with no ML background can complete workflows W1–W5 without a glossary; see [ux-requirements.md](ux-requirements.md) |
| NFR-2 | Determinism | Same input, model versions and rule-set version give the same assessment, explanation and reason codes |
| NFR-3 | Security | Backend-enforced access control; no secrets in the repository; secret scanning in CI; validated input; no applicant data in logs |
| NFR-4 | Performance | Assessing one application is interactive. Design target: p95 under 300 ms on a developer laptop, excluding network, including explanations. To be measured in B2; explanation cost is not yet measured |
| NFR-5 | Reproducibility | Pinned dependencies; seeded training; bundles carry data, code and library fingerprints; loading fails on a library mismatch (implemented in B1) |
| NFR-6 | Traceability | Immutable assessments; append-only review history; model and rule-set versions on every record |
| NFR-7 | Portability | `docker compose up` runs the full stack locally |
| NFR-8 | Maintainability | Modular monolith; the ML package independent of HTTP and the database; automated tests at unit, integration and workflow level |
| NFR-9 | Privacy | Data minimisation: no direct identifiers; barred attributes excluded from reason codes; `CODE_GENDER` excluded from model inputs |
| NFR-10 | Accessibility | Contrast, keyboard navigation and status not conveyed by colour alone (WCAG 2.1 AA as the reference) |
| NFR-11 | Basic operability | Structured application logs with request IDs, a health endpoint, clear empty, loading and error states |

## 6. Protected attributes and explanation eligibility

Decision D3 ([ADR-017](../architecture/decisions.md#adr-017-product-first-direction-and-four-batch-roadmap)).
Three questions are kept separate, because answering one does not answer the
others:

| Question | Meaning | Position |
|---|---|---|
| Model input eligibility | May the model use the feature? | `CODE_GENDER` is excluded from model inputs (existing rule, measured cost documented). **No other feature is removed** without retraining and evaluation. The scorecard of record uses age and age-derived features |
| Explanation visibility | May the feature's contribution be shown to the analyst? | **Yes, for every feature.** The complete explanation is shown and adds up to the score. Influence of a barred feature is not concealed; the feature is marked "Not used as a reason" |
| Reason-code eligibility | May the feature produce a reason code? | Only features classified *eligible*. Barred features never do, whatever their rank |

**Classes.** Each feature has one explicit class in versioned configuration:

- **eligible**: may produce a reason code;
- **barred-protected**: never produces a reason code. Age (`AGE_YEARS`,
  `DAYS_BIRTH`), gender and family status (existing rule), and features
  derived from them;
- **barred-pending**: not yet classified or classification in doubt, so
  barred until the owner decides. **A feature with no entry, including any
  new feature, is barred-pending.**

The classes are enforced in one place and tested in every reason-code path,
including aliases and derived features. They apply to reason codes and the
"not used as a reason" label only; they do not change the model.

**Initial classification** (proposed from the scorecard of record and the
feature definitions; **awaiting the owner's review**, delivered with the
Batch 2 explanation layer):

| Class | Features | Why |
|---|---|---|
| barred-protected | `AGE_YEARS`, `DAYS_BIRTH` | Age; one attribute under two names. Used by the scorecard |
| barred-protected | `EMPLOYED_RATIO`, `AGE_AT_FIRST_JOB` | Computed from age (`DAYS_EMPLOYED / DAYS_BIRTH`; age minus years employed). `EMPLOYED_RATIO` is used by the scorecard |
| barred-protected | `CODE_GENDER`, family-status fields | Existing rule; `CODE_GENDER` is not a model input |
| barred-pending | `REGION_RATING_CLIENT`, `REGION_RATING_CLIENT_W_CITY` | A rating of the applicant's area; may act as a location proxy. `REGION_RATING_CLIENT_W_CITY` is used by the scorecard |
| barred-pending | `CNT_CHILDREN`, `CNT_FAM_MEMBERS` and the per-person ratios derived from them | Family composition. Not used directly by the scorecard |
| barred-pending | Any other feature without an entry | Default |
| eligible (proposed) | External scores (`EXT_SOURCE_*`); credit-bureau and history aggregates (`BURO_*`, `PREV_*`, `INS_*`, `CC_*`); `GOODS_CREDIT_RATIO`; `DAYS_EMPLOYED`, `EMPLOYED_YEARS` | Credit behaviour and loan structure. `EXT_SOURCE_*` are opaque third-party scores, so their catalog text must say "external credit score". Employment tenure and the length of a credit history correlate with age; they are not age, and are recorded as a note for the owner |

Under this list, 4 of the scorecard's 30 features cannot produce reason codes
(`AGE_YEARS`, `DAYS_BIRTH`, `EMPLOYED_RATIO`, `REGION_RATING_CLIENT_W_CITY`),
and they carry points. The analyst sees their contribution; the reason codes
skip them.

**Limitations to state in the product** (model information area and
documentation):

- The scorecard uses age and age-derived features as inputs. Excluding them
  from reason codes hides nothing from the explanation and does not make the
  model age-neutral.
- Hiding a feature from reason codes is not a fairness measure. No fairness
  audit has been done (deferred).
- Which attributes are sensitive in a given jurisdiction is not settled by
  this project; the classes are a product decision for a portfolio
  application, not a legal classification.
- Removing age-related features from the model is a retraining and
  evaluation task and is not part of Batch 2.

## 7. Release scope summary

| Batch | Product scope |
|---|---|
| **B1 (done)** | ML core: package, feature contract, scoring, verified bundles |
| **B2** | FR-1 (API), FR-2, FR-3.1–3.5 and 3.7 (API), FR-4, FR-5 (API), FR-6 (API), FR-7 |
| **B3** | Analyst UI for FR-1, FR-3.6, FR-5, FR-6, model information |
| **B4** | Integration, demonstration data, error and empty states, Compose, setup and deployment documentation |
