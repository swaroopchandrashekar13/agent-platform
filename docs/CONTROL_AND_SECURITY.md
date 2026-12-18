# Observability, control and security (Phase 3)

Phase 3 makes the AI workforce controlled and observable: you can watch it work, see what it
costs, decide where its calls go, approve anything consequential before it happens, and stop it
at once. This page describes how each part works and what it does not do.

## Live execution monitoring

`GET /api/live` is a WebSocket. The browser sends its access token in the first message
(`{"type": "auth", "token": ...}`), never in the URL, so it can't end up in access logs. The
server then streams:

- `events`: new execution-log events for your runs (a backlog of 50 on connect),
- `runs`: open runs and runs that ended in the last 15 minutes,
- `counts`: pending approvals and unread notifications,
- `ping` every 15 seconds when nothing changes.

The feed reads from PostgreSQL every `TRACEFORGE_LIVE_POLL_SECONDS` (1 s), so it works with any
number of API processes and workers and needs no message broker. When the access token expires
the server closes with code 4401; the dashboard refreshes the token and reconnects. A client can
send `{"type": "subscribe", "run_id": ...}` to follow one run.

The **Live** page shows open runs (with pause and cancel), recently finished runs and the
streaming log, filterable by run and level.

## Cost tracking and forecasting

Every model call goes through the gateway and is recorded as a usage row (Phase 1).
`GET /api/costs/overview?days=N` groups the last N calendar days by day, model, provider, agent
and workflow, counts free, paid, demo and failed calls, and lists each agent's spend against its
monthly limit.

The forecast projects month-end spend from the last 7 days' average daily spend (or from the
month so far when fewer than 7 days have passed) and reports `on_track`, `at_risk` (projected
above the monthly limit), `over_limit` or `no_spend`. It is arithmetic on recorded spend, not a
prediction model.

`GET /api/models/stats` reports per-model calls, error rate, average, p50 and p95 latency, tokens
and cost, and whether the circuit breaker currently skips the model.

### Budget alerts

After each paid call settles, spend is compared with the daily and monthly limits. At each
threshold (default 50, 80 and 100 percent, configurable per user) one notification is raised per
period; it is never repeated for the same period. When the budget guard blocks a call, a
`budget_blocked` notification is raised (once a day per run or agent) and, inside a workflow, the run
pauses as before (`paused_budget`).

## Model routing

Phase 1 routing (free local models first, paid models only when allowed, never escalating a
small task to a large paid model) is unchanged. Phase 3 adds per-user preferences, stored in
`user_settings`:

- **Local models only**: hosted providers are excluded from automatic routing and an explicit
  request for a hosted model is refused.
- **Blocked providers and models**.
- **Preferred model per task type**: tried first for that task type when allowed.

`GET /api/routing/preview?task_type=...` shows the order a call would try and why models are
excluded. The **Settings → Routing & alerts** page edits these preferences.

### Circuit breaker

After `TRACEFORGE_CIRCUIT_BREAKER_FAILURES` (3) consecutive provider errors a model is skipped for
`TRACEFORGE_CIRCUIT_BREAKER_COOLDOWN_SECONDS` (60), then tried again. Budget refusals don't
count as errors. The breaker is per process.

## Approval engine

Two kinds of request wait for a decision:

| Kind | When | Decisions |
| --- | --- | --- |
| `step_output` | A workflow step has `requires_approval: true` | approve, approve with edited text, request changes (with feedback), reject |
| `tool_call` | An agent calls a tool that acts outside TraceForge (`external`), or a `write` tool when the agent has "require approval" on | approve, approve with edited arguments, reject |

While a request is pending the step is `awaiting_approval`; steps that depend on it wait, steps
that don't keep running. When nothing else can run, the run becomes `awaiting_approval` and the
worker lets go of it. A decision re-queues the run on a fresh graph thread; completed steps are
reused, never repeated.

- **Approve with edits**: the edited text becomes the step's output and is what later agents
  receive. Edited tool arguments are validated against the tool's schema before the call.
- **Request changes**: the agent sees its previous answer and your feedback and writes a new
  one, which comes back for review.
- **Reject**: the step fails and steps that depend on it are skipped.

An approval covers exactly the arguments it showed. If an agent retries with different
arguments, the old approval is cancelled and a new request is opened. An approved tool call is
used once.

Spec section 11 also lists sending emails, submitting applications, contacting professors,
publishing videos, purchases and deleting data. Those integrations arrive in later phases as
`external` tools, so they always go through this engine. Nothing in Phase 3 sends anything
outside TraceForge.

## Pause, stop all and global halt

- **Pause a run** (`POST /api/workflow-runs/{id}/pause`): a queued run pauses at once; a running
  run lets its running steps finish and holds the rest. **Resume** continues from there.
- **Stop all agents** (`POST /api/control/stop-all`, the red button in the sidebar): cancels all
  your open runs and pending approvals and blocks new model calls, tool calls and runs until you
  press **Resume agents**.
- **Global halt** (`POST /api/admin/halt`, admins only): the same for every user on the
  installation, for incidents.

Stops are checked by the gateway, the tool gate and the run queue, so nothing slips through a
side door. All three are written to the audit log.

## Tool registry and tool-call authorisation

Tools are registered centrally (`app/tools/`). Each declares a name, description, input schema
(Pydantic), output description, permission (`read`, `write`, `external`), auth method, rate limit
and timeout. `GET /api/tools` lists them.

Every call goes through `ToolGate.call`, which checks, in order: the tool exists and is enabled;
nobody stopped the agents; the calling agent belongs to the user and **was assigned the tool**;
the arguments validate; the per-user rate limit; approval (above). It then runs the tool with a
timeout. Every attempt, allowed or not, is stored in `tool_calls` (arguments with secret-looking
values redacted); refusals and side-effecting calls are also audited.

Workflow steps can be tool steps (`kind: "tool"`, `tool`, `tool_args`). Arguments can use
`{objective}` and `{steps.<key>}` placeholders; a step that uses another step's output must
depend on it. Saving a workflow fails if a tool step's agent isn't assigned the tool.

Built-in tools:

- `web.fetch` (read): fetches a public page and returns readable text. It resolves the host and
  refuses private, loopback, link-local and reserved addresses (including after each redirect),
  limits redirects, size and time, and strips scripts and styles.
- `notify.in_app` (write): posts a dashboard notification. Nothing leaves the platform.

## Prompt-injection protection

Untrusted text (user input, tool output, other agents' output) is always passed to models inside
`<task_input>` / quoted hand-off blocks with an instruction to treat it as data (Phase 1/2). Phase 3
adds a heuristic scanner that flags text trying to override instructions, take over the agent's
role, reveal configuration, fake a system turn, escape the wrapper or coerce tool use. Flagged
text is **not blocked** (false positives would break legitimate work); the execution records the
flags and the run log shows a `security.injection_suspected` warning. Tools only run when the
gate allows them, so injected text alone can't trigger a side effect: external tools always
need your approval.

## Sign-in sessions

- Access tokens (JWT) last 15 minutes and are kept in memory in the browser, not in
  `localStorage`.
- A refresh token is set as an `HttpOnly`, `SameSite=Strict` cookie scoped to `/api/auth`
  (`Secure` in production). Only its SHA-256 hash is stored.
- Each refresh **rotates** the token. Presenting an already-used token is treated as theft: the
  whole sign-in session is revoked and the event is audited.
- Settings → Sign-in sessions lists where you are signed in and ends one session or all.
- Ten failed sign-ins for an email within 15 minutes lock that email for 15 minutes.

Ending a session stops refreshes at once; an access token already issued stays valid until it
expires (at most 15 minutes).

## Rate limiting, input validation, headers

- `/api/*` is limited per user (or per IP before sign-in) to `TRACEFORGE_RATE_LIMIT_PER_MINUTE`
  (300); sign-in, registration and refresh to `TRACEFORGE_AUTH_RATE_LIMIT_PER_MINUTE` (20) per IP.
  Over the limit the API answers 429 with `Retry-After`. The limiter is in memory per process; a
  multi-instance deployment should put a shared limiter (for example Redis) or the load balancer in
  front. Client IPs are only taken from `X-Forwarded-For` when `TRACEFORGE_TRUST_PROXY_HEADERS` is on.
- Request bodies over 2 MB are refused with 413. All request bodies are validated by Pydantic
  schemas.
- API responses carry `Content-Security-Policy: default-src 'none'`, `X-Content-Type-Options`,
  `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`, and HSTS in
  production.

## Encrypted secrets

`/api/secrets` stores API keys and tokens encrypted with Fernet (AES-128-CBC with HMAC) under
`TRACEFORGE_SECRETS_KEY`. Values are write-only: no endpoint returns them, they never reach the
browser or an agent prompt, and tools read them server-side through `vault.read_secret`. Several
comma-separated keys can be given to rotate keys (the first encrypts, all decrypt). Without a key
the secrets API answers 503 rather than storing anything in plain text.

## Audit trail

`audit_logs` records sign-ins (and failures, without passwords), refresh-token reuse, session
ends, approval decisions, stop/resume/halt, routing-setting changes, agent permission changes and
deletions, secret changes (never values), tool refusals and side-effecting tool calls.
`GET /api/audit` returns your entries; admins can add `?all_users=true`.

## Not in Phase 3

- **Sandboxed code execution**: no tool runs code yet. A code-execution tool will only be added
  with an isolated sandbox (separate container without network or secrets).
- **Role-based access beyond admin/member**: RBAC currently means admin-only endpoints (global
  halt, all-users audit) and strict per-user ownership of every resource.
- **OpenTelemetry**: planned for Phase 6; Phase 3 metrics come from the database.
