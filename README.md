# TraceForge AI

A platform for running a team of AI agents with hard cost controls. Phase 1 built the
foundation with one working agent, Phase 2 added multi-agent orchestration, Phase 3 made the
workforce observable and controlled, Phase 4 added three complete workflows, Phase 5 added a
YouTube video pipeline, and **Phase 6** prepares it for production.

## What Phase 6 adds

- **Monitoring with OpenTelemetry**: traces for every request, workflow run, step, model call
  and tool call, plus metrics for calls, tokens, cost, latency and outcomes. Off until you turn
  it on; prompts, outputs and secrets are never recorded. Logs carry the trace id.
- **Health checks**: `/api/health/live` and `/api/health/ready` (database, migrations, storage,
  worker), and a preflight command a deployment runs before taking traffic.
- **Production guard**: in production the server refuses to start with a weak signing key, no
  vault key, the development database password, insecure CORS or cookies, or http URLs.
- **Security**: bandit rules in the linter, dependency audits, secret scanning and image
  scanning in CI, locked dependencies with hashes, hardened containers, safer client-address
  handling behind proxies.
- **Deployment, ready to run but not run**: production images, a Compose stack with Caddy
  (free TLS), a deploy script with preflight and automatic rollback, backups and restore, a
  release workflow for images, and an opt-in, approval-gated deploy job.
- **Performance**: a load test script, and the dashboard's busiest page made 7× faster
  (226 requests a second with 20 clients on one process, no errors).

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md), [docs/OPERATIONS.md](docs/OPERATIONS.md) and
[docs/SECURITY.md](docs/SECURITY.md).

## What Phase 5 added

- **YouTube video pipeline**: researches a topic from your notes and similar videos, plans the
  angle, writes a script, has it reviewed, and waits for your approval. It then narrates the
  script with a free offline voice, renders a 1080p video with subtitles and makes a thumbnail.
- **Videos page**: watch and download each video, edit its title, description, tags and
  privacy, connect your YouTube channel, publish, and see its statistics.
- **Publishing always needs approval**: uploads are off unless the deployment turns them on,
  and even then each upload stops for your approval of the exact metadata. Videos default to
  private.

See [docs/YOUTUBE_PIPELINE.md](docs/YOUTUBE_PIPELINE.md).

## What Phase 4 added

- **Job search and application prep**: searches free job boards, scores postings against your
  profile, tailors your resume without inventing anything, runs an honesty check, writes a
  cover letter and files it all in an application tracker. You approve the resume and the
  letter; applying stays with you.
- **PhD research and professor discovery**: finds recent papers and active researchers on your
  topic (OpenAlex and arXiv), matches them with your interests, has a reviewer check the
  claims, and drafts a first email to each. Drafts have no address and are never sent.
- **AI research assistant**: answers a question from your knowledge base, papers and preprints,
  cites every claim, fact-checks the citations, and saves the approved report.
- Profile, Applications, Research outreach and Knowledge base pages.
- New tools: job search, OpenAlex, arXiv, knowledge base, trackers, email drafts, and an
  `email.send` tool that is off by default and always needs approval.

See [docs/WORKFLOWS_PHASE_4.md](docs/WORKFLOWS_PHASE_4.md).

## What Phase 3 added

- **Live execution monitoring** over a WebSocket: open runs, a streaming execution log, pause
  and cancel from the Live page.
- **Cost tracking**: spend by day, model, provider, agent and workflow, agent budget use,
  model health (error rate, p50/p95 latency) and a month-end forecast. Budget alerts at 50, 80
  and 100 percent of a limit, and a notification when a call is blocked.
- **Model routing controls**: local models only, blocked providers or models, a preferred
  model per task type, a preview of where a call would go, and a circuit breaker that skips a
  failing model for a while.
- **Approval engine**: steps can require review (approve, edit then approve, request changes,
  reject), and tools that act outside TraceForge always wait for approval, with editable
  arguments. Runs wait without holding a worker and continue without repeating finished work.
- **Stop controls**: pause a run, stop all your agents at once, and an admin-only global halt.
- **Security**: a central tool registry with per-agent tool assignment and call authorisation,
  a web-fetch tool that blocks private addresses, an encrypted secret vault, 15-minute access
  tokens kept in memory with rotating `HttpOnly` refresh cookies and reuse detection, sign-in
  lockout, rate limits, security headers, a body-size limit, prompt-injection flagging and an
  audit trail.
- Dashboard: Live, Approvals, Costs and Settings pages, a notifications bell and a "Stop all
  agents" button.

Nothing in Phase 3 sends email, publishes or deploys anything, and paid model calls stay off
unless you turn them on in two places. See [docs/CONTROL_AND_SECURITY.md](docs/CONTROL_AND_SECURITY.md).

## What Phase 2 added

- **Workflows**: a validated graph of steps, each run by one agent. Independent steps run in
  parallel, a step can wait for several others, and a step can run only if an earlier output
  matches a condition. Workflows are compiled to LangGraph graphs.
- **Orchestrator**: give it an objective in plain language and it plans a workflow from your
  active agents (with a model through the gateway, or a transparent rule-based planner when no
  model can plan), saves it and queues a run. It verifies each step's output, sends failed
  checks back to the agent as feedback, retries failed steps and joins the final output.
- **Task queue and workers** on PostgreSQL (`SKIP LOCKED` with leases), no broker needed.
- **Persistent state and recovery**: LangGraph checkpoints in PostgreSQL plus stored step
  results. If a worker dies, another one resumes the run and completed steps are not repeated.
- **Agent-to-agent messages**: each finished step hands its output to the steps that need it.
- **Execution log** per run, per-run budgets enforced by the gateway, cancel and resume.
- Dashboard: Workflows, workflow detail with a stage view, and a live run page (polling).

See [docs/ORCHESTRATION.md](docs/ORCHESTRATION.md).

## What Phase 1 built

- Sign up and sign in (JWT). The first account becomes admin.
- Create, edit, clone, deactivate and delete agents, or add one from a template.
- **Research Brief Agent**: give it a question or material, get back a structured Markdown brief.
- Model gateway that prefers free local models (Ollama), blocks paid models unless you turn them
  on in two places, and enforces daily, monthly, provider, model and agent limits.
- Dashboard: overview, agents, agent runs, execution history, model catalog, budget settings and
  spend charts.

Without Ollama or any API key, runs are answered by an offline **demo provider**. Its output starts
with `[DEMO OUTPUT ...]` and the dashboard marks it "Demo output, not from an AI model".

Planned but not built yet (shown as "Coming next" in the sidebar): knowledge base and memory,
the job and research workflows, and the YouTube pipeline. See
[docs/ASSESSMENT_AND_PLAN.md](docs/ASSESSMENT_AND_PLAN.md).

## Run it locally

Requirements: Python 3.12+, Node 22, PostgreSQL 16 (or Docker), optionally Ollama.

### With Docker

```
docker compose up --build                    # database, API on :8000, dashboard on :5173
docker compose --profile ollama up --build   # also starts a local Ollama server
```

### Without Docker

```
# database
createuser traceforge --pwprompt            # password: traceforge (local only)
createdb -O traceforge traceforge
createdb -O traceforge traceforge_test

# backend
cd backend
cp .env.example .env                         # then set TRACEFORGE_JWT_SECRET
uv venv && uv pip install -e ".[dev,otel]"
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --reload --port 8000

# dashboard (second terminal)
cd frontend
npm install
npm run dev                                  # http://localhost:5173
```

API docs are served at http://localhost:8000/docs (turned off in production).

## Tests

```
cd backend && .venv/bin/pytest -q            # needs the traceforge_test database
cd frontend && npm test && npm run typecheck && npm run build
```

Backend tests run against real PostgreSQL. Model providers are mocked, so tests never call a paid
API.

## Docs

- [Assessment and plan](docs/ASSESSMENT_AND_PLAN.md): architecture, schema, security, costs, roadmap
- [Model gateway](docs/MODEL_GATEWAY.md): routing and cost controls
- [Orchestration](docs/ORCHESTRATION.md): workflows, orchestrator, queue, recovery
- [Control and security](docs/CONTROL_AND_SECURITY.md): live feed, costs, routing, approvals, stops, tools, sessions, secrets, audit
- [Phase 4 workflows](docs/WORKFLOWS_PHASE_4.md): job, PhD and research workflows, tools, email
- [YouTube pipeline](docs/YOUTUBE_PIPELINE.md): video production, publishing approval, statistics
- [Deployment](docs/DEPLOYMENT.md): production stack, deploy and rollback, releases
- [Deploy on AWS (free plan)](docs/DEPLOY_AWS.md): one t3.micro, HTTPS for portal.swaroopchand.in
- [Operations](docs/OPERATIONS.md): health checks, logs, traces and metrics, alerts, backups, runbooks, load test
- [Security](docs/SECURITY.md): threat model, controls, known limits, go-live checklist
- [Environment variables](docs/ENVIRONMENT.md)

## Layout

```
backend/   FastAPI app, gateway, agent runtime, Alembic migrations, tests
frontend/  React + TypeScript dashboard
deploy/    Production Compose stack, Caddy, deploy/backup/restore scripts, monitoring config
docs/      Plan and reference docs
```
