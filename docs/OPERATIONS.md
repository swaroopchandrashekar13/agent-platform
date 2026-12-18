# Operating TraceForge

## Health checks

| Endpoint | Use | Checks |
| --- | --- | --- |
| `GET /api/health/live` | liveness (restart if failing) | the process answers |
| `GET /api/health/ready` | readiness (send traffic only when 200) | database, migrations at head, media storage writable, in-process worker running |
| `GET /api/health` | legacy | database |

`/api/health/ready` answers 503 when a check fails. It is public, so it only lists check names
and true/false. For details run, on the server:

```bash
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.production \
  run --rm --no-deps api python -m app.core.preflight
```

Health checks are not rate limited and are not logged.

## Logs

Every log line is JSON (structlog) with a UTC timestamp, level, event name and, during a
request, its `request_id`. When tracing is on, lines also carry `trace_id` and `span_id`, so a
log line can be opened as a trace. The `x-request-id` response header gives the id for a
request; a caller-supplied id is kept only if it is up to 64 plain characters.

Containers keep 5 × 20 MB of logs each (`docker compose logs api`).

## Traces and metrics (OpenTelemetry)

Turn on with `TRACEFORGE_OTEL_ENABLED=true` and start the bundled collector, Jaeger and
Prometheus:

```bash
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.production \
  --profile observability up -d
ssh -L 16686:localhost:16686 -L 9090:localhost:9090 you@server   # Jaeger and Prometheus
```

They listen on the server's loopback address only. To send data to another backend (Grafana
Cloud, Honeycomb, Datadog and so on) point `OTEL_EXPORTER_OTLP_ENDPOINT` at it instead; any
OTLP/HTTP receiver works. `TRACEFORGE_OTEL_SAMPLE_RATIO` keeps a share of traces (1.0 = all).

Spans:

| Span | Attributes |
| --- | --- |
| HTTP request (automatic) | route template, method, status |
| `workflow.execute` | run id, final status |
| `workflow.step` | run id, step key, kind, tool, status |
| `gateway.complete` | task type, requested and chosen model, provider, input and output tokens, cost, demo flag, attempts, outcome |
| `tool.call` | tool, agent, run, step, outcome (succeeded, failed, denied, awaiting_approval) |
| SQL and outgoing HTTP (automatic) | statement with placeholders, host |

Metrics: `traceforge.model.calls` (by model, provider, outcome), `traceforge.model.tokens`,
`traceforge.model.cost` (USD), `traceforge.model.duration`, `traceforge.workflow.runs` (by
status), `traceforge.workflow.steps`, `traceforge.workflow.step.duration`,
`traceforge.tool.calls` (by tool and outcome), plus the standard HTTP server metrics.

Never recorded: prompts, model output, objectives, tool arguments or results, secrets and email
addresses. A test runs a full workflow and checks that none of its text reaches any span.

Starter alerts are in `deploy/observability/alerts.yml`: failing workflows, model errors, budget
denials, a spend spike, tool denials, slow models and missing telemetry. The metric names there
follow the collector's usual Prometheus naming; check them in Prometheus once data arrives and
adjust if your collector version names them differently. Routing alerts to email or chat
(Alertmanager) is left to you.

## Backups

```bash
deploy/backup.sh                   # database (pg_dump custom format) + media, with checksums
deploy/restore.sh backups/<stamp>  # asks you to type 'restore' first
```

`deploy.sh` takes a backup before every upgrade. `backup.sh` keeps the newest 14
(`KEEP_BACKUPS`). Backups sit on the same server, so also copy `deploy/backups/` somewhere else
(another machine or storage you control), for example nightly from cron:

```
15 2 * * * /srv/agent-platform/deploy/backup.sh >> /var/log/traceforge-backup.log 2>&1
```

Test a restore on a spare machine now and then. A backup that has never been restored is a
guess.

## Rotating secrets

- **JWT secret**: change `TRACEFORGE_JWT_SECRET` and redeploy. Everyone signs in again.
- **Vault key**: put the new key first and keep the old one after it,
  `TRACEFORGE_SECRETS_KEY=new,old`, then redeploy. Secrets are read with either key and written
  with the new one. Remove the old key once every secret has been saved again.
- **Database password**: change it in PostgreSQL (`ALTER ROLE traceforge PASSWORD '…'`) and in
  `deploy/.env.production`, then redeploy.
- **Provider and YouTube credentials**: replace them in `deploy/.env.production` (deployment
  keys) or in the user's secret vault in the dashboard (per-user keys).

## Runbooks

**Runs are queued but nothing happens.** Check `docker compose ps worker` and the worker logs.
Runs whose worker died are picked up again after `TRACEFORGE_WORKER_LEASE_SECONDS`; completed
steps are not repeated.

**Agents stopped with "Stopped: …".** Someone used the stop control; resume from the Control
page. Budget pauses show as `paused_budget`; raise the budget or wait for the next period.

**Readiness says migrations are false.** The code is newer than the database. Run the
`migrate` service (`deploy.sh` does this) and check its output.

**Model errors spike.** The circuit breaker skips a failing model for
`TRACEFORGE_CIRCUIT_BREAKER_COOLDOWN_SECONDS` and falls back to the next candidate. Check the
provider's status and `/api/providers/health`.

**Disk is filling up.** Media is the usual cause: check each user's usage, lower
`TRACEFORGE_MEDIA_MAX_USER_BYTES`, or delete old videos from the Videos page.

## Load test

`backend/scripts/loadtest.py` registers throwaway users on a local server and measures the
dashboard's read endpoints and workflow throughput. It refuses non-local servers unless given
`--allow-remote`. Run the server with `TRACEFORGE_RATE_LIMIT_ENABLED=false`, or the rate limiter
is what you measure.

Results on the build machine (4 vCPUs, one API process with in-process workers, PostgreSQL on
the same machine, demo model):

| | Before Phase 6 changes | After |
| --- | --- | --- |
| Read endpoints, 20 concurrent clients | 154 req/s, p50 117 ms, p95 252 ms | 226 req/s, p50 74 ms, p95 177 ms |
| `/api/overview`, one client | 38 ms | 5 ms |
| Workflow runs (3 agent steps + review) | 20 runs in 2.9 s | 40 runs in 7.1 s |
| Errors | 0 | 0 |

The main gain came from caching provider health checks for 15 seconds
(`TRACEFORGE_PROVIDER_HEALTH_CACHE_SECONDS`) and checking providers side by side; the overview
page used to contact every provider on every load. Real model calls take seconds, so with a
real model workflow throughput is set by the model, not by TraceForge.
