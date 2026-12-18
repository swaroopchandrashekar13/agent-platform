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
| `TRACEFORGE_ACCESS_TOKEN_MINUTES` | `15` | Access-token lifetime. The browser keeps it in memory and refreshes it. |
| `TRACEFORGE_REFRESH_TOKEN_DAYS` | `14` | How long a sign-in lasts without use. Refresh tokens rotate on every use. |
| `TRACEFORGE_COOKIE_SECURE` | unset | Force the `Secure` flag on the refresh cookie. Unset means on in production only. |
| `TRACEFORGE_SECRETS_KEY` | unset | Fernet key(s) for the encrypted secret vault, comma-separated to rotate (first one encrypts). Generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Without it the secrets API is off. |
| `TRACEFORGE_RATE_LIMIT_ENABLED` | `true` | Per-process API rate limiting. |
| `TRACEFORGE_RATE_LIMIT_PER_MINUTE` | `300` | Requests per minute per user (or IP before sign-in). |
| `TRACEFORGE_AUTH_RATE_LIMIT_PER_MINUTE` | `20` | Sign-in, registration and refresh requests per minute per IP. |
| `TRACEFORGE_LOGIN_FAILURES_PER_15_MINUTES` | `10` | Failed sign-ins for one email before it is locked for 15 minutes. |
| `TRACEFORGE_TRUST_PROXY_HEADERS` | `false` | Take the client IP from `X-Forwarded-For`. Turn on only behind a proxy you control. |
| `TRACEFORGE_CIRCUIT_BREAKER_FAILURES` | `3` | Consecutive provider errors before a model is skipped. |
| `TRACEFORGE_CIRCUIT_BREAKER_COOLDOWN_SECONDS` | `60` | How long a failing model is skipped. |
| `TRACEFORGE_TOOL_HTTP_TIMEOUT_SECONDS` | `20` | Timeout for tools that fetch web pages. |
| `TRACEFORGE_TOOL_HTTP_MAX_BYTES` | `1000000` | Largest response a fetch tool reads (search tools allow three times this). |
| `TRACEFORGE_OPENALEX_MAILTO` | unset | Operator contact for OpenAlex's polite pool. Never a user's address. |
| `TRACEFORGE_EMAIL_SEND_ENABLED` | `false` | Allows the `email.send` tool. Every send still waits for the user's approval. |
| `TRACEFORGE_SMTP_HOST` | unset | SMTP server for `email.send`. Sending stays off without it. |
| `TRACEFORGE_SMTP_PORT` | `587` | SMTP port. |
| `TRACEFORGE_SMTP_STARTTLS` | `true` | Use STARTTLS. |
| `TRACEFORGE_SMTP_FROM_ADDRESS` | unset | From address. The SMTP user name and password are the user's vault secrets `smtp_username` and `smtp_password`. |
| `TRACEFORGE_MEDIA_ROOT` | `./data/media` | Where voice-overs, videos and thumbnails are stored (one folder per user). Put it on a persistent volume. |
| `TRACEFORGE_FFMPEG_PATH` / `TRACEFORGE_FFPROBE_PATH` | `ffmpeg` / `ffprobe` | Media binaries. ffmpeg needs libflite (voice) and libx264. |
| `TRACEFORGE_MEDIA_TIMEOUT_SECONDS` | `300` | Time limit for each ffmpeg command. |
| `TRACEFORGE_MEDIA_MAX_VIDEO_SECONDS` | `900` | Longest video a script may produce. |
| `TRACEFORGE_MEDIA_MAX_USER_BYTES` | `2000000000` | Media storage per user. |
| `TRACEFORGE_YOUTUBE_CLIENT_ID` | unset | Google OAuth client for connecting YouTube channels. |
| `TRACEFORGE_YOUTUBE_CLIENT_SECRET` | unset | Its secret. Server-side only. |
| `TRACEFORGE_YOUTUBE_REDIRECT_URI` | `http://localhost:8000/api/youtube/callback` | Must match the OAuth client's redirect URI. |
| `TRACEFORGE_YOUTUBE_PUBLISH_ENABLED` | `false` | Allow uploads at all. Each upload still needs the user's approval. |
| `TRACEFORGE_FRONTEND_BASE_URL` | `http://localhost:5173` | Where the YouTube OAuth callback sends the browser back to. |
| `TRACEFORGE_LIVE_POLL_SECONDS` | `1` | How often the live WebSocket feed checks for new events. |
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
| `TRACEFORGE_PROXY_HOPS` | `1` | Number of reverse proxies in front of the API. With `TRACEFORGE_TRUST_PROXY_HEADERS=true` the client address is read this many entries from the right of `X-Forwarded-For`. |
| `TRACEFORGE_PROVIDER_HEALTH_CACHE_SECONDS` | `15` | How long a provider health check result is reused by the dashboard. |
| `TRACEFORGE_DB_POOL_SIZE` | `10` | Database connections kept open per process. |
| `TRACEFORGE_DB_MAX_OVERFLOW` | `10` | Extra connections a process may open under load. |
| `TRACEFORGE_DB_POOL_RECYCLE_SECONDS` | `1800` | Reopen connections older than this. |
| `TRACEFORGE_DB_STATEMENT_TIMEOUT_MS` | `30000` | Cancel any single SQL statement that runs longer (0 turns it off). |
| `TRACEFORGE_EXPOSE_API_DOCS` | unset | Interactive API docs at `/docs`. Unset means on, except in production. |
| `TRACEFORGE_OTEL_ENABLED` | `false` | Send OpenTelemetry traces and metrics. Needs the `otel` extra (included in the Docker image). |
| `TRACEFORGE_OTEL_SERVICE_NAME` | `traceforge-api` | Service name on traces and metrics. |
| `TRACEFORGE_OTEL_SAMPLE_RATIO` | `1.0` | Share of traces kept (0 to 1). |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://localhost:4318` | Standard OpenTelemetry variable: where OTLP/HTTP data is sent. Other `OTEL_*` variables (headers, intervals) work as documented by OpenTelemetry. |
| `TRACEFORGE_TEST_DATABASE_URL` | `.../traceforge_test` | Used by the test suite only. Tests drop and recreate the schema in this database. |

Frontend (Vite):

| Variable | Default | Purpose |
| --- | --- | --- |
| `VITE_API_BASE` | `/api` | API base path or URL used by the browser. |
| `VITE_API_PROXY` | `http://localhost:8000` | Dev server proxy target for `/api`. |

Production values and the startup guard are described in [DEPLOYMENT.md](DEPLOYMENT.md).

Provider keys are server-side only. They are never placed in prompts, API responses, logs or the
frontend bundle.
