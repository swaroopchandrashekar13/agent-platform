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
