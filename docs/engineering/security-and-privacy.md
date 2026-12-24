# Security and privacy

Status: revised 2026-12-11 (ADR-017). This is a portfolio application running
on public and synthetic data. The controls below are the security
fundamentals a credit-analysis tool should have, kept proportionate. They are
designed so the application behaves as a real decision-support tool should,
without claiming certification or regulatory compliance. Implemented so far:
the model-bundle integrity controls (Batch 1). The rest is planned for
Batches 2–4.

## 1. Data classification

| Class | Examples in this system | Handling |
|---|---|---|
| Public | Code, docs, aggregate metrics, model cards | Repository |
| Restricted dataset | Home Credit competition CSVs and row-level derivatives | Local only; never committed, published, shown in screenshots or loaded into a public deployment |
| Operational (synthetic) | Demo applicants, applications, assessments, recommendations | Database; treated as if personal data (access control, traceability, no logging of values) |
| Secrets | Token-signing key, database password | Environment or secret store; never in the repository, images or logs |

Raw competition data is not redistributed. Users download it from Kaggle after
accepting the competition rules. Whether a model trained on it can be
published is unresolved. By decision D5 **no model bundle trained on
competition data is published** until redistribution rights are verified; the
demonstration uses a bundle built locally, and tests use synthetic fixtures.

## 2. Data minimisation, protected attributes and explanations

- No direct identifiers in the input contract: no name, national ID, phone,
  email, address or date of birth. Age enters as relative days, as in the
  dataset.
- `CODE_GENDER` is excluded from model inputs (existing rule, with its
  measured AUC cost documented).
- **Model input, explanation visibility and reason-code eligibility are three
  separate properties** (decision D3,
  [product-requirements.md](../product/product-requirements.md#6-protected-attributes-and-explanation-eligibility)).
  Age and its aliases, gender and family status never appear in reason codes.
  Each feature has an explicit class (eligible, barred-protected,
  barred-pending); a feature with no entry is barred-pending. The
  classification is configuration, enforced in every reason-code path and
  tested.
- Barred features are **not hidden from the explanation**. Their contribution
  stays in the complete breakdown, marked "Not used as a reason".
- Aliases and derived features are real: the scorecard of record uses age as
  two features (`AGE_YEARS`, `DAYS_BIRTH`), one derived from age
  (`EMPLOYED_RATIO`) and a region rating. They contribute points, so
  excluding them from reason codes **does not remove their influence from the
  model**, and does not demonstrate fairness. No existing feature is removed
  without retraining and evaluation.
- **Not validated for real lending decisions.** The models were trained on a
  public competition dataset; no fairness, regulatory or out-of-time
  validation has been done. This is stated in the README and the model
  information area.
- The project does not make a legal classification of every attribute. Which
  further attributes are sensitive in a given jurisdiction is not settled
  here; the owner reviews the classification.
- Explanations describe the model, not causes. Human review stays necessary
  for consequential credit decisions.
- Fairness analysis would read protected attributes offline, for auditing
  only. It is deferred.

## 3. Authentication and authorisation

- Password login: argon2id hashes, lockout after repeated failures,
  short-lived access tokens (15 minutes) signed with a secret from the
  environment, refresh by logging in again. OIDC is deferred.
- Two roles, analyst and administrator, enforced in the backend on every
  endpoint through a declared permission per route and tested for each role.
  The frontend only hides controls.
- Every recorded action carries the acting user.
- Demo users are created by a seed command from environment variables, never
  from committed credentials.
- Separation of duties and approval workflows are deferred together with the
  extra roles they need.

## 4. Application security

| Area | Control |
|---|---|
| Input validation | Pydantic models with `extra="forbid"`; contract ranges; request size limits |
| Injection | SQLAlchemy parameterised queries only; no string-built SQL |
| Deserialisation | Model bundles contain JSON and CSV only; nothing is unpickled on load (ADR-015). The loader verifies the manifest against a trusted SHA-256 supplied from outside the bundle (the `model_versions` table, from Batch 2), then every file, before parsing. Bundles are loaded only from the configured bundle directory and never accepted via upload |
| Transport | TLS in any hosted deployment; secure cookie flags if cookies are used |
| Headers and CORS | `X-Content-Type-Options`, `Referrer-Policy`, `frame-ancestors 'none'`, a content security policy; CORS allow-list of the application's own origin |
| Rate limiting | On login |
| Errors | problem+json without stack traces or input echo |
| Dependencies | Pinned; vulnerability audit of Python and Node dependencies in CI |
| Secrets | `.env` git-ignored, `.env.example` with placeholders; gitleaks in CI; startup refuses placeholder secrets outside development |
| Containers | Non-root user, slim base images, no secrets in layers |
| LLM usage | None. No language model scores, explains or writes reason codes (ADR-008) |

## 5. Traceability

- Assessments, recommendations and review events are insert-only. The
  application database role cannot update or delete them.
- Every recommendation, note, override, take and release is a review event with
  user, time and request ID. Details never include applicant attribute values.
- Every assessment names the exact model versions, contract version, rule-set
  version and input hash that produced it.
- Tamper-evident audit chains and security event logging beyond application
  logs are deferred.

## 6. Threats considered (summary)

| Threat | Mitigation |
|---|---|
| Unauthorised change of a recommendation | Backend access control, insert-only records, override justification required, history |
| Altered business rules to change suggestions | Rule-set versions are immutable and stored with each assessment; creating one is an administrator-only action |
| Model artifact tampering | Trusted digest from the database plus per-file hashes; read-only bundle volume. Does not cover someone who can change both the bundle and the database record |
| Data exfiltration via logs or errors | No bodies or features in logs; redaction test; generic error messages |
| Credential stuffing | Lockout, rate limiting on login, argon2id |
| Dataset leakage into public artifacts | Git ignore rules, no dataset rows in fixtures, screenshots from synthetic data only |
| Explanations leaking a protected attribute as a reason | Eligibility list with aliases; default exclude; tests on every path |

## 7. Regulatory context

The design follows privacy-by-design practice: minimisation, purpose
limitation, access control, traceability, retention. A real deployment that
processes personal data would need a lawful basis for processing, data-subject
rights handling, retention schedules and breach-notification procedures under
the data-protection law of the lender's jurisdiction. It would also need
information-security controls such as those in ISO/IEC 27001:2022, and
credit-specific requirements such as adverse-action notices and model risk
management. Mapping the design to specific articles or controls needs legal
and compliance review. This document does not claim compliance.
