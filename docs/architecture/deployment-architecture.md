# Deployment and operations

Status: the local Docker Compose stack is implemented and was verified
locally on 2026-12-21 (`compose.yaml`, `backend/Dockerfile`,
`frontend/Dockerfile`, `frontend/nginx.conf`, `.env.example`). Nothing is
deployed to a hosted environment. The local stack comes
first; a hosted deployment follows only if the owner wants one. Deployment is
kept simple on purpose: it exists to run the product, not to demonstrate
infrastructure.

## 1. Local deployment (Docker Compose)

```mermaid
flowchart LR
    subgraph host[Developer machine]
        browser[Browser]
        subgraph compose[docker compose]
            web[web<br/>nginx serving the built SPA,<br/>proxies /api]
            api[api<br/>FastAPI, uvicorn]
            migrate[migrate<br/>one-off: alembic upgrade]
            db[(postgres<br/>volume pgdata)]
            bundles[(bundles volume<br/>read-only for api)]
        end
        trainer[Training CLI<br/>runs on the host]
        data[(Dataset directory<br/>outside the repo)]
    end

    browser --> web --> api --> db
    migrate --> db
    api --> bundles
    trainer --> data
    trainer -->|export bundle| bundles
```

| Service | Image | Notes |
|---|---|---|
| `web` | Multi-stage: node build, then nginx | Static assets only; no secrets |
| `api` | Python 3.11 slim, non-root user | Serving dependencies only (no plotting libraries); the same package the tests exercise |
| `migrate` | Same image as `api` | Runs before `api` starts |
| `postgres` | Official PostgreSQL image | Named volume; not exposed beyond the compose network except in development |

There is no worker, queue or monitoring container. Assessment is a
synchronous request, so none is needed.

**Bootstrap.** A single command (planned: `make demo`, or documented
`docker compose` steps) runs migrations, creates demonstration users from
environment variables, loads demonstration applicants and history profiles,
and registers a model bundle with its trusted digest. **The bundle is a local
demonstration bundle** built by the owner from their own copy of the
competition data with `creditrisk-train` and mounted into the `api` container
as a read-only volume (decision D5). No bundle trained on competition data is
published, committed or baked into an image until redistribution rights are
verified; a model trained on the data is treated as a derivative of it. Without
a bundle the application starts and reports scoring as unavailable.

Secrets in local development come from a git-ignored `.env`, created from the
committed `.env.example`.

## 2. Deployment (Batch 4 instructions)

The same images can run on one host or a container platform with a managed
PostgreSQL. Batch 4 delivers written instructions, not infrastructure code or
a hosted instance. Requirements for any hosted deployment:

- TLS in front of the application and an HTTP to HTTPS redirect.
- Secrets from the platform's secret store, never baked into images.
- The bundle directory read-only for the API, with the trusted digest taken
  from the database.
- One `api` instance is enough; the API is stateless.
- A public demonstration uses synthetic data only. Rows from the competition
  dataset never leave the local machine.
- No paid resource is created without the owner's explicit approval.

## 3. Logging and operability

The product needs to be diagnosable, not to run an observability stack.

**Logs.** JSON, one event per line: `timestamp`, `level`, `logger`, `message`,
`request_id`, `user_id` (pseudonymous ID), `route`, `status`, `duration_ms`,
and for assessments `model_versions`, `rule_set_version`, `assessment_id`.

**Never logged:** request bodies, applicant attributes, feature values,
tokens, passwords, secrets. A test enforces this.

**Health.** `GET /health/live` (process up) and `GET /health/ready` (database
reachable, the primary model bundle loaded and verified).

**Failure visibility.** A model that cannot load makes assessment return
`MODEL_UNAVAILABLE` and shows as *scoring failed* on the affected
application; it does not take the rest of the application down.

## 4. Deferred: monitoring and observability stack

Prometheus and Grafana, alert rules, score and feature drift (PSI),
delayed-label performance and champion–challenger agreement tracking are
deferred. The project has a static public dataset and no live traffic, so
there is nothing for them to watch. Reconsider if the application serves live
traffic. The metrics the bundle stores at training time (holdout metrics,
reference PD quantiles) are kept, and remain available to such work.

## 5. Operational runbook topics (written with implementation)

Start, stop and reset the local stack; register a model bundle and set its
role; add a rule-set version; create a user; restore the database from a dump;
rotate the token-signing secret.

## 6. As built: running the stack

```bash
cp .env.example .env        # replace every placeholder; .env is git-ignored
docker compose up --build   # then open http://localhost:8080
```

- Services: `db` (PostgreSQL 16), `api` (migrates, registers the bundles it finds,
  loads demonstration data when `CRI_SEED_DEMO=1`, then serves), `web` (nginx).
- `CRI_BUNDLE_HOST_DIR` is mounted read-only at `/models`. The expected content is
  a training run directory with `bundle_digests.json` and `bundles/`. The
  manifest digests in that file are checked when the bundles load. Without
  bundles the API starts but cannot score, and says so.
- The API image installs the packages in place so the Alembic migrations stay
  beside the code, and runs as a non-root user.
- Demonstration users: `admin`, `analyst`, `analyst2`, `analyst3`, all with the
  password set as `CRI_SEED_PASSWORD`.
