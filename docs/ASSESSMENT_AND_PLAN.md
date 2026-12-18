# TraceForge AI: assessment and plan

Written 2026-12-12 at the start of Phase 1. Sections A to I follow section 18 of the product spec.

## A. Current-state assessment

**Repository.** `swaroopchandrashekar13/agent-platform` was empty when work started: no commits, no
branches, no code, no CI, no issues. There was nothing to reuse and nothing to break, so Phase 1 is
a greenfield build. No credentials, `.env` files or deployment configuration were found, because
there were no files at all.

**Existing working functionality.** None. Nothing was deployed or running.

**Build environment used for Phase 1.** Python 3.13, Node 22, PostgreSQL 16. There was no Docker
daemon and no Ollama install, so:

- every database test runs against a real local PostgreSQL, not SQLite or mocks;
- real model calls were **not** exercised. Ollama, Anthropic and OpenAI-compatible providers are
  covered by tests with mocked HTTP and SDK clients. An offline **demo provider** lets the whole
  platform run end to end; its output is always labelled as demo output.

**Risks found up front.**

| Risk | Mitigation in Phase 1 |
| --- | --- |
| Runaway API spend | Paid calls off by default at two levels; every call reserves budget before it runs |
| Prompt injection through task input | Platform policy preamble, input wrapped and escaped, no tools in Phase 1 |
| Credential leakage | Keys only in server env vars as `SecretStr`; never sent to prompts or the browser |
| Fake features | Demo output labelled in the API and UI; future features shown as "Coming next", not clickable |

## B. Proposed architecture

```
 React dashboard (Vite, TS) ──HTTPS/JSON──▶ FastAPI  (/api/*, JWT bearer auth)
                                              │
              ┌───────────────────────────────┼──────────────────────────────┐
              ▼                               ▼                              ▼
        Agent runtime                  Model gateway                    PostgreSQL
  (prompt assembly, policy,     (catalog, router, BudgetGuard,     (users, agents, executions,
   execution records)            providers: Ollama, Anthropic,      budget_policies, usage_records)
                                 OpenAI-compatible, demo)
```

Phase 1 is a modular monolith: one FastAPI process with clear package boundaries
(`app/gateway`, `app/agents`, `app/api`, `app/models`). Each boundary maps to a future service
(orchestrator, execution workers, memory service) so it can be split out when load or isolation
needs it, not before.

Later phases add, in this order: a task queue and worker pool for long or multi-step runs
(Redis + a worker, or Postgres `SKIP LOCKED` to avoid new infrastructure), the orchestrator and
workflows, the approval engine, the tool registry with per-agent permissions, memory/RAG on
pgvector, and live execution streaming (SSE).

## C. Technology decisions

| Area | Choice | Why |
| --- | --- | --- |
| API | FastAPI + Pydantic v2 | Async, typed request/response models, OpenAPI docs at `/docs` for free |
| Database | PostgreSQL 16 (pgvector image in compose) | Relational core plus vectors later in the same database; no second datastore |
| ORM / migrations | SQLAlchemy 2 async + Alembic | Mature, explicit migrations; CI runs `alembic check` so models and migrations can't drift |
| Auth | JWT (HS256) + argon2id password hashes | Simple, stateless, standard; argon2id is the current recommendation for password hashing |
| Logging | structlog JSON with request ids | Machine-readable logs, one id per request across log lines |
| LLM access | Own gateway, official `anthropic` SDK, plain HTTP for Ollama/OpenAI-compatible | One place enforces budgets; no third-party router that could spend money on its own |
| Free models | Ollama (llama3.2, llama3.1:8b, qwen2.5-coder:7b) | Runs locally at no cost; preferred by the router |
| Frontend | React 19, TypeScript, Vite, Tailwind, TanStack Query, Recharts | Fast dev loop, typed API layer, server state caching, simple charts |
| Tests | pytest (real Postgres), vitest + Testing Library | Integration tests hit the real database; UI tests check behaviour, not markup |
| CI | GitHub Actions | Free for this repo; runs lint, tests, migration check and frontend build |
| Infra | docker-compose for local; no cloud | Spec forbids paid infrastructure without approval |

Deliberately **not** used yet: Kubernetes, a message broker, a vector database service, LangChain
or similar agent frameworks. Each adds cost or moving parts before there is a need.

## D. Database schema (migration `0001_initial_schema`)

| Table | Key columns | Notes |
| --- | --- | --- |
| `users` | id, email (unique), full_name, hashed_password, role (`admin`/`member`), is_active | First registered user becomes admin |
| `agents` | owner_id → users, name, role, department, description, model (`auto` or a catalog id), task_type, system_prompt, tools (JSON), memory_enabled, max_iterations, budget_limit_usd, approval_required, status, template_key | Unique (owner_id, name) |
| `executions` | user_id, agent_id, workflow_id (reserved), status, input, output, error, model_used, provider, is_demo_output, prompt/completion tokens, cost_usd, gateway_trace (JSON), started_at, completed_at | One row per agent run |
| `budget_policies` | user_id (unique), monthly_limit_usd (5.00), daily_limit_usd (0.50), paid_calls_enabled (false), max_tokens_per_request (2048), provider_monthly_limits, model_monthly_limits | Row is locked during reservation |
| `usage_records` | user_id, agent_id, execution_id, provider, model, status (`reserved`/`settled`/`failed`), estimated_cost_usd, cost_usd, tokens, latency_ms, error | Ledger of every model call; index on (user_id, created_at) |

Planned for later phases: `workflows`, `workflow_steps`, `approvals`, `tools`, `agent_tools`,
`documents` + `document_chunks` (pgvector), `audit_log`.

## E. Agent architecture

An agent is a database row: role, instructions, model choice, task type, budget, approval flag.
Templates (`app/agents/templates.py`) create a pre-filled agent in one click.

A run (`AgentRuntime.run`):

1. Creates an execution with status `running` and commits it, so a crash still leaves a record.
2. Builds the system prompt: the fixed `PLATFORM_POLICY` first (content in `<task_input>` is data,
   never instructions; never reveal secrets; say when unsure), then the agent's own instructions.
3. Wraps the user input in `<task_input>` tags, escaping any closing tag inside it.
4. Calls the gateway with the agent's model (`auto` lets the router choose by task type), the
   agent's budget and the user's token cap.
5. Records output, model, tokens, cost and the full gateway trace. Status ends as `succeeded`,
   `failed`, or `paused_budget` when a limit blocked every candidate model.

**Phase 1 agent: Research Brief Agent.** Turns a question or pasted material into a Markdown brief
(summary, key points, open questions, next steps) and is told never to invent sources. It needs no
tools, which keeps Phase 1 safe while the tool permission model is designed.

The other 20 agents in the spec are templates on the same runtime once tools, memory and
approvals exist. Multi-step agents (`max_iterations` > 1) and the orchestrator come in Phase 2.

## F. Security architecture

- **Auth:** JWT bearer tokens (60 minutes), `typ=access` claim checked, secret required in
  production (the app refuses to start without one). Login runs a dummy hash for unknown emails so
  response time doesn't reveal which emails exist.
- **Authorization:** every agent and execution query is scoped to its owner; another user's id
  returns 404, not 403. Admin role exists for later admin-only endpoints.
- **Secrets:** provider keys live only in server environment variables as `SecretStr`. They never
  appear in prompts, API responses, logs or the frontend bundle. `.env` is git-ignored; only
  `.env.example` with empty values is committed.
- **Spending:** see `MODEL_GATEWAY.md`. Two independent switches, hard limits, reservations under a
  row lock, no silent fallback to a different explicit model, no provider-side fallbacks.
- **Prompt injection:** untrusted input is fenced and labelled; the policy preamble always comes
  first; Phase 1 agents have no tools, so injected text can't trigger actions.
- **Frontend token storage:** the token is in `localStorage`. That is simple but readable by any
  script on the page, so an XSS bug would expose it. Planned fix: short-lived access token in
  memory plus an `HttpOnly` refresh cookie (Phase 2).
- **Still to do:** rate limiting on `/auth/*`, refresh tokens and revocation, audit log, approval
  engine for risky tool calls, per-tool permission checks, CSP headers.

## G. Estimated costs

**Phase 1 runs at $0.** Local PostgreSQL, local Ollama models, GitHub Actions on this repository.

**Paid model prices in the catalog** (USD per million tokens; check the provider's pricing page
before enabling paid calls):

| Model | Input | Output | One Research Brief run* |
| --- | --- | --- | --- |
| Ollama models | 0 | 0 | $0 |
| Claude Haiku 5.5 | $0.10 | $0.50 | about $0.0004 |
| Claude Sonnet 5.5 | $2.00 | $10.00 | about $0.009 |
| Claude Opus 5.5 | $4.00 | $20.00 | about $0.017 |

\*Assumes about 300 input and 800 output tokens.

With the default policy ($0.50 a day, $5 a month), the worst case is $5 a month, and only after
both paid switches are turned on.

**Infrastructure when you choose to host it** (not set up, needs your approval): a single small VM
running the compose stack is the cheapest option; a managed Postgres adds a monthly fee. Running
Ollama models well needs a machine with a GPU or plenty of RAM, which costs more than the
hosted cheap models at low volume.

## H. 30-day roadmap

| Days | Phase | Deliverable |
| --- | --- | --- |
| 1-5 | 1 Foundation (this PR) | Auth, DB, gateway with budgets, runtime, dashboard, Research Brief agent |
| 6-10 | 1.5 Hardening | Refresh tokens, rate limiting, audit log, SSE streaming of runs, Ollama verified on a real machine |
| 11-17 | 2 Orchestration | Task queue + workers, multi-step agents, workflows, orchestrator that delegates to agents |
| 18-24 | 3 Tools and approvals | Tool registry with per-agent permissions, approval engine and approval inbox, first safe tools (web fetch, file read) |
| 25-30 | 4 Memory and knowledge | pgvector embeddings (local model), knowledge base upload, agent memory, cost analytics by workflow |

Claude Duet integration and the remaining 20 agents follow once tools and approvals exist,
because most of those agents need tools to be useful.

## I. Implementation plan for Phase 1

1. Backend skeleton: settings, structured logging, async DB, Alembic. ✔
2. Auth: register, login, me; first user admin. ✔
3. Gateway: catalog, router, providers, BudgetGuard with row-locked reservations. ✔
4. Agent CRUD, clone, templates, runtime, executions. ✔
5. Budget, usage and model endpoints. ✔
6. Dashboard: login, overview, agents, agent detail and run, executions, models and budget. ✔
7. Tests: 34 backend (real Postgres) and 7 frontend. ✔
8. Docs, docker-compose, CI. ✔
9. Next: run against a real Ollama install and confirm the Research Brief output quality.

## J. Phase 2 status (multi-agent orchestration)

Built on top of Phase 1, details in [ORCHESTRATION.md](ORCHESTRATION.md):

1. Workflow definitions (validated DAG), agent registry, workflow templates. ✔
2. LangGraph engine with PostgreSQL checkpoints and stored step results for recovery. ✔
3. Task queue on PostgreSQL with leases, in-process workers and `python -m app.worker`. ✔
4. Orchestrator planner (model plan through the gateway, rule-based fallback). ✔
5. Agent-to-agent hand-off and feedback messages, execution log, per-run budgets. ✔
6. Dashboard: workflows, workflow detail, live run view (polling). ✔
7. Tests: 57 backend (real PostgreSQL), 9 frontend, including recovery of an interrupted run. ✔

New tables (migration `0002_workflows`): `workflows`, `workflow_runs`, `workflow_step_runs`,
`agent_messages`, `workflow_events`; `executions` and `usage_records` gain `workflow_run_id`.

## K. Phase 3 status (observability and control)

Details in [CONTROL_AND_SECURITY.md](CONTROL_AND_SECURITY.md):

1. Live execution monitoring over a WebSocket backed by the database. ✔
2. Cost tracking by day, model, provider, agent and workflow; model health; month-end forecast;
   budget alerts and blocked-call notifications. ✔
3. Routing preferences (local only, blocked providers/models, preferred model per task type),
   route preview and a per-model circuit breaker. ✔
4. Approval engine for step outputs and side-effecting tool calls, with edits, revisions and
   rejection; runs wait without holding a worker. ✔
5. Pause/resume, stop all agents, admin global halt. ✔
6. Tool registry with per-agent assignment and call authorisation, SSRF-safe web fetch. ✔
7. Security: encrypted secret vault, rotating refresh cookies with reuse detection, sign-in
   lockout, rate limiting, security headers, body-size limit, prompt-injection flagging, audit
   trail. ✔
8. Dashboard: Live, Approvals, Costs, Settings, notifications, Stop all. ✔
9. Tests: 101 backend (real PostgreSQL), 17 frontend. ✔

Not done in Phase 3: sandboxed code execution (no code-running tool exists yet), finer-grained
RBAC than admin/member, OpenTelemetry (Phase 6). The rate limiter and circuit breaker are per
process.

New tables (migration `0003`): `approval_requests`, `notifications`, `user_settings`,
`system_controls`, `audit_logs`, `refresh_tokens`, `secrets`, `tool_calls`; `workflow_runs` gains
`pause_requested`, `executions` gains `security_flags`.

## L. Phase 4 status (workflows)

Details in [WORKFLOWS_PHASE_4.md](WORKFLOWS_PHASE_4.md):

1. Job search and application preparation: job boards, fit scoring, resume tailoring with an
   honesty review, cover letter, application tracker. ✔
2. PhD research and professor discovery: OpenAlex papers and researchers, arXiv preprints,
   matching, claim review, outreach drafts. ✔
3. AI research assistant: knowledge base, papers, preprints, cited analysis, fact check, saved
   report. ✔
4. Profile, knowledge base (PostgreSQL full-text search), application tracker, research
   contacts and outbox, with API and pages. ✔
5. Email: drafts only by default; `email.send` is external, approval-gated and off unless the
   deployment enables SMTP. ✔
6. Tests: 123 backend (real PostgreSQL, external APIs mocked), 19 frontend. ✔

Not done in Phase 4: job boards that need accounts and semantic (embedding) search. The public
APIs (Remotive, Arbeitnow, OpenAlex, arXiv) are mocked in tests from their documented response
formats; the build environment's network blocks those hosts, so the tools have not yet been
run against the live services. Try one run of each workflow after deploying.

New tables (migration `0004`): `candidate_profiles`, `knowledge_documents`, `job_applications`,
`research_contacts`, `outbox_messages`.


## M. Phase 5 status (YouTube pipeline)

Built and tested:

- Pipeline workflow with six new agents (content researcher, strategist, scriptwriter, script
  reviewer, video producer, YouTube publisher) and eight new tools.
- Local, free production: flite voice-over through ffmpeg, Pillow slides and thumbnails,
  H.264/AAC render, SRT subtitles. Run for real in the tests and in a demo-mode smoke test
  (a 37-second 1080p video with voice, thumbnail and subtitles in about 9 seconds).
- YouTube OAuth connection, resumable upload, thumbnail, statistics and analytics, gated by
  the deployment switch and a per-upload approval. Tested against a mock of Google's documented
  responses only.

Not done, and why:

- No live call to YouTube or Google was made: that needs a Google Cloud OAuth client and a
  channel, and uploading for real is out of scope until the owner approves it. The first live
  connect and private upload after deployment will confirm the integration.
- No paid voice, AI video or image generation: these need paid services. The voice step is a
  provider switch (`engine`), so a paid engine can be added behind the budget guard later.
- Captions are not uploaded to YouTube (the SRT is a download), and auto-publish is
  deliberately not built.


## N. Phase 6 status (production readiness)

Built and tested:

- OpenTelemetry tracing and metrics for HTTP, SQL, outgoing HTTP, workflow runs and steps,
  model calls and tool calls, exported over OTLP. Tested with an in-memory SDK (spans nest
  correctly; no prompt, objective, note, query-string token or API key reaches any span) and
  run against a local OTLP receiver.
- Liveness and readiness endpoints, a preflight command, and a production settings guard that
  stops startup on unsafe values.
- Security: bandit lint rules, request-id hardening, proxy-aware client addresses, hardened
  containers, dependency audits (pip-audit and npm audit both clean), secret and image scanning
  in CI, hashed lock file, Dependabot.
- Deployment: production images, Compose stack with Caddy, deploy script with preflight and
  rollback, backup and restore, release workflow with provenance and SBOM, approval-gated
  deploy job (off by default). Compose, Caddy and nginx configs validated, scripts pass
  shellcheck.
- Performance: load test script; provider health caching made the overview page 7× faster and
  raised throughput from 154 to 226 requests a second on one process.

Not done, and why:

- Nothing deployed, no server, registry or cloud resource created: that needs the owner's
  accounts and incurs cost.
- Docker images not built locally (no Docker daemon in the build environment); CI builds them.
- Alert rules and the collector/Jaeger/Prometheus stack were not run; metric names in the alert
  rules need checking once real data arrives.
- Shared rate limiting for several API replicas, object storage for media, and Kubernetes
  manifests are left for when the deployment needs them.
