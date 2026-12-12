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
    access_token_minutes: int = 60
    allow_registration: bool = True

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

    # Workflow workers (task queue on PostgreSQL). Workers run inside the API process by default;
    # set worker_enabled=false there and run `python -m app.worker` to scale them separately.
    worker_enabled: bool = True
    worker_concurrency: int = 2
    worker_lease_seconds: float = 120.0
    worker_poll_seconds: float = 1.0
    step_retry_backoff_seconds: float = 2.0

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
