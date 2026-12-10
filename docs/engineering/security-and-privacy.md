# Security and privacy

Status: Phase 0 design. This is a portfolio system running on public and
synthetic data. The controls below are designed so the system behaves as a
real decision-support tool should, without claiming certification or
regulatory compliance.

## 1. Data classification

| Class | Examples in this system | Handling |
|---|---|---|
| Public | Code, docs, aggregate metrics, model cards | Repository |
| Restricted dataset | Home Credit competition CSVs and row-level derivatives | Local only; never committed, published, shown in screenshots or loaded into a public deployment |
| Operational (synthetic) | Demo applicants, applications, decisions | Database; treated as if personal data (access control, audit, no logging) |
| Secrets | JWT signing key, database password | Environment or secret manager; never in the repository, images or logs |

Raw competition data is not redistributed. Users download it from Kaggle
after accepting the competition rules. Whether a model trained on it can be
published as a demo bundle is an open question, to be resolved against those
rules before any publication.

## 2. Data minimisation and protected attributes

- No direct identifiers in the input contract: no name, national ID, phone,
  email, address or date of birth. Age enters as relative days, as in the
  dataset.
- `CODE_GENDER` is excluded from model inputs (existing rule, with its
  measured AUC cost documented). The cost was measured on the earlier
  split.
- Protected attributes (gender, family status, age) never appear in reason
  codes. One shared list is enforced in every explanation path.
- Fairness analysis reads protected attributes offline for auditing only.

## 3. Authentication and authorisation

- Password login (MVP): argon2id hashes, account lockout after repeated
  failures, short-lived access tokens (15 min) signed with a secret from the
  environment, refresh by re-login. OIDC is a future extension.
- RBAC enforced in the backend on every endpoint through a declared
  permission per route, tested as a matrix. The frontend only hides controls.
- Separation of duties: no self-approval of policies or models; no review of
  one's own submitted application.
- Demo users are created by a seed command from environment variables, never
  from committed credentials.

## 4. Application security

| Area | Control |
|---|---|
| Input validation | Pydantic models with `extra="forbid"`; contract ranges; request size limits; CSV row, column and size limits; CSV formula-injection neutralisation in exports |
| Injection | SQLAlchemy parameterised queries only; no string-built SQL |
| Deserialisation | Model bundles contain JSON and CSV only; nothing is unpickled on load (ADR-015). The loader verifies the manifest against a trusted SHA-256 supplied from outside the bundle (the registry, from Batch 2), then every file, before parsing. Bundles are loaded only from the controlled bundle store and never accepted via upload |
| Transport | TLS in cloud deployment; HSTS; secure cookie flags if cookies are used |
| Headers | CSP, `X-Content-Type-Options`, `Referrer-Policy`, `frame-ancestors 'none'` |
| CORS | Allow-list of the SPA origin only |
| Rate limiting | On login and batch upload |
| Errors | problem+json without stack traces or input echo |
| Dependencies | Pinned; pip-audit and npm audit in CI; regular updates |
| Secrets | `.env` git-ignored, `.env.example` with placeholders; gitleaks in CI; startup refuses placeholder secrets outside development |
| Containers | Non-root user, slim base images, no secrets in layers |
| LLM usage | None in the platform. The existing optional reason-code wording via an external LLM API is not part of the platform |

## 5. Audit logging

- Append-only `audit_events` for every state change and for security events
  (login success and failure, permission denied).
- Events carry actor, action, entity, request ID and a details object
  without applicant attribute values.
- Tamper evidence by hash chain (R2).
- Audit records are readable only by the governance and admin roles.

## 6. Threats considered (summary)

| Threat | Mitigation |
|---|---|
| Unauthorised decision change | RBAC, insert-only decisions, override reason required, audit |
| Policy manipulation to approve risky loans | Versioned policies, separation of duties, activation audit, replay |
| Model artifact tampering | sha256 verification, read-only bundle volume, registry approval |
| Data exfiltration via logs or errors | No bodies or features in logs; redaction tests; generic error messages |
| Credential stuffing | Lockout, rate limiting, argon2id |
| Dataset leakage into public artifacts | Git ignore rules, no dataset rows in fixtures, screenshots from synthetic data only |

## 7. Regulatory context

The design follows privacy-by-design practice: minimisation, purpose
limitation, access control, audit, retention. A real deployment that
processes personal data would need a lawful basis for processing, data-subject
rights handling, retention schedules and breach-notification procedures under
the data-protection law of the lender's jurisdiction. It would also need
information-security controls such as those in ISO/IEC 27001:2022, and
credit-specific requirements such as adverse-action notices and model risk
management. Mapping the design to specific articles or controls needs legal
and compliance review. This document does not claim compliance.
