"""Application settings, loaded from environment variables (see docs/ENVIRONMENT.md)."""

from __future__ import annotations

import secrets
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="TRACEFORGE_", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_json: bool = True

    database_url: str = "postgresql+asyncpg://traceforge:traceforge@localhost:5432/traceforge"

    # Auth
    jwt_secret: SecretStr | None = None
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    # Refresh tokens live in an HttpOnly cookie and rotate on every use.
    refresh_token_days: int = 14
    # None means: Secure cookies everywhere except development and test.
    cookie_secure: bool | None = None
    allow_registration: bool = True

    # Security controls
    rate_limit_enabled: bool = True
    rate_limit_per_minute: int = 300  # per user (or per IP when not signed in)
    auth_rate_limit_per_minute: int = 20  # login, register and refresh, per IP
    login_failures_per_15_minutes: int = 10  # per email address
    # Only trust X-Forwarded-For when a reverse proxy you control sets it.
    trust_proxy_headers: bool = False
    # How many reverse proxies you run in front of the API (1 for the bundled Caddy setup).
    # The client address is read that many entries from the right of X-Forwarded-For.
    proxy_hops: int = 1
    # Fernet key(s) for the secret vault, comma separated (newest first) to allow rotation.
    # Generate one with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    secrets_key: SecretStr | None = None

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    # Cost controls. Paid calls need BOTH this deployment-wide switch AND the user's own
    # budget policy switch to be on. Both default to off.
    paid_calls_enabled: bool = False
    # The offline demo provider lets the platform run end to end with no model at all.
    # Its output is always labelled as demo output.
    demo_provider_enabled: bool = True

    # Providers (all optional). Secrets are never sent to agent prompts or the frontend.
    ollama_base_url: str = "http://localhost:11434"
    anthropic_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openai_compat_api_key: SecretStr | None = None
    openai_compat_base_url: str | None = None
    # Optional JSON file with extra model catalog entries (see docs/MODEL_GATEWAY.md).
    model_catalog_path: str | None = None

    provider_timeout_seconds: float = 120.0
    # How long a provider health check result is reused (dashboard and overview page).
    provider_health_cache_seconds: float = 15.0
    # A model that fails this many times in a row is skipped for the cool-down period.
    circuit_breaker_failures: int = 3
    circuit_breaker_cooldown_seconds: float = 60.0

    # Tools
    tool_http_timeout_seconds: float = 20.0
    tool_http_max_bytes: int = 1_000_000
    # Optional operator contact for OpenAlex's "polite pool". Never set it to a user's address.
    openalex_mailto: str | None = None

    # Email (Phase 4). Drafts always stay in the TraceForge outbox. Sending is off unless the
    # deployment turns it on, and even then every send waits for the user's approval.
    # The SMTP user name and password come from the user's secret vault
    # (secrets "smtp_username" and "smtp_password"), never from prompts or the frontend.
    email_send_enabled: bool = False
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_starttls: bool = True
    smtp_from_address: str | None = None

    # Media (Phase 5). Generated voice-overs, videos and thumbnails are stored here, one folder
    # per user, and only served to their owner. Rendering uses the local ffmpeg binary; the
    # voice-over uses ffmpeg's built-in flite speech synthesiser (free, offline).
    media_root: str = "./data/media"
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    media_timeout_seconds: float = 300.0
    media_max_video_seconds: int = 900
    media_max_user_bytes: int = 2_000_000_000

    # YouTube (Phase 5). The OAuth client belongs to the deployment (a Google Cloud project);
    # each user's refresh token is kept in their secret vault. Uploading is off unless the
    # deployment turns it on, and even then every upload waits for the user's approval.
    youtube_client_id: str | None = None
    youtube_client_secret: SecretStr | None = None
    youtube_redirect_uri: str = "http://localhost:8000/api/youtube/callback"
    youtube_publish_enabled: bool = False
    # Where the OAuth callback sends the browser afterwards.
    frontend_base_url: str = "http://localhost:5173"

    # Database connection pool (per process). Keep pool_size + max_overflow, times the number of
    # API and worker processes, below PostgreSQL's max_connections.
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_pool_recycle_seconds: int = 1800
    # Any single SQL statement is cancelled after this long (0 turns the limit off).
    db_statement_timeout_ms: int = 30_000

    # Interactive API docs at /docs. None means: on except in production.
    expose_api_docs: bool | None = None

    # OpenTelemetry (Phase 6). When on, traces and metrics go over OTLP/HTTP to the endpoint in
    # the standard OTEL_EXPORTER_OTLP_ENDPOINT variable (default http://localhost:4318).
    # Needs the optional extra: pip install "traceforge-backend[otel]".
    otel_enabled: bool = False
    otel_service_name: str = "traceforge-api"
    otel_sample_ratio: float = Field(default=1.0, ge=0.0, le=1.0)

    # Live monitoring (WebSocket): how often the server checks for new events.
    live_poll_seconds: float = 1.0

    # Workflow workers (task queue on PostgreSQL). Workers run inside the API process by default;
    # set worker_enabled=false there and run `python -m app.worker` to scale them separately.
    worker_enabled: bool = True
    worker_concurrency: int = 2
    worker_lease_seconds: float = 120.0
    worker_poll_seconds: float = 1.0
    step_retry_backoff_seconds: float = 2.0

    @property
    def secure_cookies(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.environment == "production"

    @property
    def api_docs_enabled(self) -> bool:
        if self.expose_api_docs is not None:
            return self.expose_api_docs
        return self.environment != "production"

    def production_problems(self) -> tuple[list[str], list[str]]:
        """Settings that are unsafe for production: (errors that stop startup, warnings).

        Messages name the setting, never its value.
        """
        errors: list[str] = []
        warnings: list[str] = []
        if self.jwt_secret is None or len(self.jwt_secret.get_secret_value()) < 32:
            errors.append("TRACEFORGE_JWT_SECRET must be set to a random value of 32+ characters")
        if self.secrets_key is None:
            errors.append("TRACEFORGE_SECRETS_KEY must be set (Fernet key for the secret vault)")
        if "traceforge:traceforge@" in self.database_url:
            errors.append("TRACEFORGE_DATABASE_URL uses the development password")
        for origin in self.cors_origins:
            if origin == "*" or not origin.startswith("https://"):
                errors.append("TRACEFORGE_CORS_ORIGINS must list https:// origins only")
                break
        if self.cookie_secure is False:
            errors.append("TRACEFORGE_COOKIE_SECURE must not be false in production")
        if not self.frontend_base_url.startswith("https://"):
            errors.append("TRACEFORGE_FRONTEND_BASE_URL must be an https:// address")
        if self.youtube_client_id and not self.youtube_redirect_uri.startswith("https://"):
            errors.append("TRACEFORGE_YOUTUBE_REDIRECT_URI must be an https:// address")
        if self.log_level.upper() == "DEBUG":
            warnings.append("TRACEFORGE_LOG_LEVEL is DEBUG; logs will be very large")
        if self.demo_provider_enabled:
            warnings.append(
                "The offline demo model is on; its output is labelled as demo output. "
                "Set TRACEFORGE_DEMO_PROVIDER_ENABLED=false once a real model is configured"
            )
        if self.allow_registration:
            warnings.append("Anyone who can reach the site can register an account")
        if self.expose_api_docs:
            warnings.append("Interactive API docs are exposed at /docs")
        return errors, warnings

    def resolved_jwt_secret(self) -> str:
        if self.jwt_secret is not None:
            return self.jwt_secret.get_secret_value()
        if self.environment == "production":
            raise RuntimeError("TRACEFORGE_JWT_SECRET must be set in production")
        return _ephemeral_secret()


@lru_cache
def _ephemeral_secret() -> str:
    # Development only: tokens stop working when the process restarts.
    return secrets.token_urlsafe(48)


@lru_cache
def get_settings() -> Settings:
    return Settings()
