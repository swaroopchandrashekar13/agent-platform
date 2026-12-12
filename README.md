# TraceForge AI

A platform for running a team of AI agents with hard cost controls. Phase 1 built the
foundation with one working agent; **Phase 2** adds multi-agent orchestration.

## What Phase 2 adds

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

Planned but not built yet (shown as "Coming next" in the sidebar): live execution streaming,
knowledge base and memory, approvals, tools. See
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
uv venv && uv pip install -e ".[dev]"
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --reload --port 8000

# dashboard (second terminal)
cd frontend
npm install
npm run dev                                  # http://localhost:5173
```

API docs are served at http://localhost:8000/docs.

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
- [Environment variables](docs/ENVIRONMENT.md)

## Layout

```
backend/   FastAPI app, gateway, agent runtime, Alembic migrations, tests
frontend/  React + TypeScript dashboard
docs/      Plan and reference docs
```
