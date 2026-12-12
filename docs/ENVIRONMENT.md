# Environment variables

All backend settings are read from environment variables with the `TRACEFORGE_` prefix, or from
`backend/.env` (git-ignored). Copy `backend/.env.example` to start. Never commit real values.

| Variable | Default | Purpose |
| --- | --- | --- |
| `TRACEFORGE_ENVIRONMENT` | `development` | `development`, `test` or `production`. Production refuses to start without a JWT secret. |
| `TRACEFORGE_LOG_LEVEL` | `INFO` | Log level. |
| `TRACEFORGE_LOG_JSON` | `true` | JSON logs (`false` gives readable console logs). |
| `TRACEFORGE_DATABASE_URL` | `postgresql+asyncpg://traceforge:traceforge@localhost:5432/traceforge` | Async SQLAlchemy URL. |
| `TRACEFORGE_JWT_SECRET` | unset | Signing secret for access tokens. Unset in development means a random secret per process, so tokens stop working on restart. **Required in production.** |
| `TRACEFORGE_JWT_ALGORITHM` | `HS256` | JWT algorithm. |
| `TRACEFORGE_ACCESS_TOKEN_MINUTES` | `60` | Token lifetime. |
| `TRACEFORGE_ALLOW_REGISTRATION` | `true` | Allow self sign-up. The first user becomes admin. Turn off after creating your account. |
| `TRACEFORGE_CORS_ORIGINS` | `["http://localhost:5173"]` | JSON list of allowed browser origins. |
| `TRACEFORGE_PAID_CALLS_ENABLED` | `false` | Deployment-wide switch for paid models. Paid calls also need the user's own budget switch. |
| `TRACEFORGE_DEMO_PROVIDER_ENABLED` | `true` | Offline demo provider used as the last resort. Its output is always labelled as demo output. |
| `TRACEFORGE_OLLAMA_BASE_URL` | `http://localhost:11434` | Local Ollama server (free models). |
| `TRACEFORGE_ANTHROPIC_API_KEY` | unset | Anthropic key. Paid. |
| `TRACEFORGE_OPENROUTER_API_KEY` | unset | OpenRouter key. |
| `TRACEFORGE_OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | OpenRouter endpoint. |
| `TRACEFORGE_OPENAI_COMPAT_API_KEY` | unset | Key for any OpenAI-compatible endpoint. |
| `TRACEFORGE_OPENAI_COMPAT_BASE_URL` | unset | Base URL for that endpoint (for example a local vLLM or LM Studio server). |
| `TRACEFORGE_MODEL_CATALOG_PATH` | unset | JSON file that adds or overrides catalog entries. See `MODEL_GATEWAY.md`. |
| `TRACEFORGE_PROVIDER_TIMEOUT_SECONDS` | `120` | Timeout for each provider call. |
| `TRACEFORGE_WORKER_ENABLED` | `true` | Run workflow workers inside the API process. Set `false` and run `python -m app.worker` to scale workers separately. |
| `TRACEFORGE_WORKER_CONCURRENCY` | `2` | Workflow runs one worker processes at the same time. |
| `TRACEFORGE_WORKER_LEASE_SECONDS` | `120` | How long a claimed run stays locked to a worker without a heartbeat. After that another worker recovers it. |
| `TRACEFORGE_WORKER_POLL_SECONDS` | `1` | How often an idle worker checks the queue. |
| `TRACEFORGE_STEP_RETRY_BACKOFF_SECONDS` | `2` | First retry delay for a failed step; doubles on each retry. |
| `TRACEFORGE_TEST_DATABASE_URL` | `.../traceforge_test` | Used by the test suite only. Tests drop and recreate the schema in this database. |

Frontend (Vite):

| Variable | Default | Purpose |
| --- | --- | --- |
| `VITE_API_BASE` | `/api` | API base path or URL used by the browser. |
| `VITE_API_PROXY` | `http://localhost:8000` | Dev server proxy target for `/api`. |

Provider keys are server-side only. They are never placed in prompts, API responses, logs or the
frontend bundle.
