# Deployment, monitoring and observability

Status: Phase 0 design. No deployment assets exist yet (no Dockerfile,
no compose file). The local stack comes first. Cloud deployment follows only
once the local stack is reliable.

## 1. Local deployment (Docker Compose)

```mermaid
flowchart LR
    subgraph host[Developer machine]
        browser[Browser]
        subgraph compose[docker compose]
            web[web<br/>nginx serving built SPA,<br/>proxies /api]
            api[api<br/>FastAPI, uvicorn]
            worker[worker<br/>same image as api]
            migrate[migrate<br/>one-off: alembic upgrade]
            db[(postgres<br/>volume pgdata)]
            bundles[(bundles volume<br/>read-only for api/worker)]
            prom[prometheus - R2 profile]
            graf[grafana - R2 profile]
        end
        trainer[Training CLI<br/>runs on host or as one-off container]
        data[(Dataset directory<br/>outside the repo)]
    end

    browser --> web --> api --> db
    worker --> db
    api --> bundles
    worker --> bundles
    trainer --> data
    trainer -->|export bundle| bundles
    prom -->|scrape /metrics| api
    prom -->|scrape /metrics| worker
    graf --> prom
```

| Service | Image | Notes |
|---|---|---|
| `web` | multi-stage: node build, then nginx | Static assets only; no secrets |
| `api` | Python 3.11 slim, non-root user | Serving dependencies only (no SHAP or plotting libraries) |
| `worker` | same as `api`, different command | Batch jobs, queue period roll-over, monitoring snapshots |
| `migrate` | same as `api` | Runs before `api` starts |
| `postgres` | official PostgreSQL 16 | Named volume; not exposed beyond the compose network except in dev |
| `prometheus`, `grafana` | official | Compose profile `monitoring`, added in R2 |

Bootstrap: `make demo` (planned) runs migrations, seeds roles, demo users and
synthetic applicants, and registers a model bundle. The bundle is either
built locally from the user's own copy of the dataset, or a pre-built demo
bundle if publishing one is approved (open question: a trained model is a
derivative of competition data).

Secrets in local development come from a git-ignored `.env`, created from
the committed `.env.example`.

## 2. Cloud deployment (later phase)

Same images, deployed to a managed container platform with managed
PostgreSQL. The provider is chosen in that phase. Requirements:

- TLS termination at the platform edge; HTTP to HTTPS redirect; HSTS.
- Secrets from the platform's secret manager, never baked into images.
- Bundle storage on object storage, read-only for the API, verified by sha256.
- One `api` replica is enough; horizontal scaling stays possible because the
  API is stateless.
- Public demo uses synthetic data only. Imported dataset rows never leave the
  local machine.
- No paid resources are created without the owner's explicit approval.

## 3. Monitoring architecture

```mermaid
flowchart TB
    subgraph app[Application]
        api[API] -->|structured JSON logs| stdout[(stdout)]
        api -->|/metrics| m1[RED + scoring metrics]
        worker[Worker] -->|/metrics| m2[job metrics]
        worker -->|daily| snap[Monitoring snapshot job<br/>PSI, agreement, decision mix,<br/>delayed-label metrics]
        snap --> db[(monitoring_snapshots)]
    end
    m1 --> prom[Prometheus - R2]
    m2 --> prom
    prom --> graf[Grafana dashboards - R2]
    prom --> alerts[Alert rules - R2]
    db --> ui[Monitoring page in the web app]
    stdout --> logs[Container log driver / platform logs]
```

There are two kinds of monitoring, deliberately kept apart:

- **Operational** (is the service healthy): Prometheus metrics, logs, health
  checks.
- **Model and decision** (is the model still valid, what is the policy
  doing): computed by the snapshot job from database records, shown in the
  app. These need history and labels, not scrape intervals.

## 4. Observability requirements

### Logs

- JSON, one event per line: `timestamp`, `level`, `logger`, `message`,
  `request_id`, `user_id` (pseudonymous ID), `route`, `status`,
  `duration_ms`, and for scoring `model_version`, `policy_version`,
  `assessment_id`.
- **Never logged**: request bodies, applicant attributes, feature values,
  tokens, passwords, secrets. A log-redaction test enforces this.

### Metrics (Prometheus naming)

| Metric | Type | Labels |
|---|---|---|
| `http_requests_total` | counter | route, method, status |
| `http_request_duration_seconds` | histogram | route, method |
| `scoring_duration_seconds` | histogram | model_role, model_version |
| `predictions_total` | counter | model_version |
| `prediction_pd` | histogram (fixed PD buckets) | model_version |
| `decisions_total` | counter | policy_version, recommendation |
| `review_queue_open` / `review_queue_held` | gauge | — |
| `capacity_exceptions_total` | counter | policy_version |
| `batch_job_rows_total` | counter | status |
| `model_bundle_load_failures_total` | counter | — |

Labels never carry applicant or user identifiers.

### Model and decision signals (snapshot job)

Score PSI and top-feature PSI against the bundle's reference distribution;
missing-rate drift; champion–challenger band agreement; recommendation mix
and override rate; delayed-label AUC, calibration and precision@K once
outcomes are recorded. Thresholds and actions:
[evaluation-strategy.md](../ml/evaluation-strategy.md#5-online-monitoring-metrics).

### Initial alert rules (R2)

| Alert | Condition |
|---|---|
| API error rate | 5xx > 2% over 10 min |
| Scoring latency | p95 > 300 ms over 15 min |
| Bundle load failure | any |
| Score drift | daily score PSI ≥ 0.25 |
| Capacity exceptions | any in the current period |

## 5. Operational runbook topics (to be written with implementation)

Start, stop and reset the local stack; register and promote a model bundle;
activate a policy; reprocess a failed batch job; restore the database from a
dump; rotate the JWT secret.
