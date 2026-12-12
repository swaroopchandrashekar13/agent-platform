"""The model gateway: routing, provider fallback, budget enforcement and usage accounting."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.gateway.base import (
    ChatMessage,
    Provider,
    ProviderError,
    ProviderRequest,
    estimate_tokens,
)
from app.gateway.budget import BudgetDenied, BudgetGuard
from app.gateway.providers.anthropic_provider import AnthropicProvider
from app.gateway.providers.demo import DemoProvider
from app.gateway.providers.ollama import OllamaProvider
from app.gateway.providers.openai_compat import OpenAICompatibleProvider
from app.gateway.registry import ModelCatalog, ModelSpec
from app.gateway.router import route

log = get_logger(__name__)


@dataclass
class GatewayRequest:
    user_id: uuid.UUID
    system: str
    messages: list[ChatMessage]
    model: str = "auto"  # catalog id or "auto"
    task_type: str = "general"
    max_tokens: int = 1024
    temperature: float | None = None
    agent_id: uuid.UUID | None = None
    execution_id: uuid.UUID | None = None
    workflow_run_id: uuid.UUID | None = None


@dataclass
class Attempt:
    model: str
    provider: str
    # "ok" | "budget_denied" | "provider_error" | "not_configured" | "skipped" | "unknown_model"
    outcome: str
    detail: str | None = None
    latency_ms: int | None = None

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v is not None}


@dataclass
class GatewayResult:
    text: str
    model: str
    provider: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal
    latency_ms: int
    is_demo: bool
    attempts: list[Attempt] = field(default_factory=list)


class GatewayError(Exception):
    def __init__(self, message: str, attempts: list[Attempt], *, budget_blocked: bool) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.budget_blocked = budget_blocked


class ModelGateway:
    def __init__(
        self,
        *,
        catalog: ModelCatalog,
        providers: dict[str, Provider],
        guard: BudgetGuard,
        demo_enabled: bool,
    ) -> None:
        self.catalog = catalog
        self.providers = providers
        self.guard = guard
        self.demo_enabled = demo_enabled

    @classmethod
    def from_settings(
        cls, settings: Settings, sessionmaker: async_sessionmaker[AsyncSession]
    ) -> ModelGateway:
        def secret(value) -> str | None:
            return value.get_secret_value() if value is not None else None

        timeout = settings.provider_timeout_seconds
        providers: dict[str, Provider] = {
            "demo": DemoProvider(enabled=settings.demo_provider_enabled),
            "ollama": OllamaProvider(settings.ollama_base_url, timeout=timeout),
            "anthropic": AnthropicProvider(secret(settings.anthropic_api_key), timeout=timeout),
            "openrouter": OpenAICompatibleProvider(
                "openrouter",
                settings.openrouter_base_url,
                secret(settings.openrouter_api_key),
                timeout=timeout,
            ),
            "openai_compat": OpenAICompatibleProvider(
                "openai_compat",
                settings.openai_compat_base_url,
                secret(settings.openai_compat_api_key),
                timeout=timeout,
            ),
        }
        return cls(
            catalog=ModelCatalog.load(settings.model_catalog_path),
            providers=providers,
            guard=BudgetGuard(sessionmaker, paid_globally_enabled=settings.paid_calls_enabled),
            demo_enabled=settings.demo_provider_enabled,
        )

    def candidates(self, request: GatewayRequest) -> list[ModelSpec]:
        if request.model == "auto":
            return route(self.catalog, request.task_type, include_demo=self.demo_enabled)
        spec = self.catalog.get(request.model)
        if spec is None:
            raise GatewayError(
                f"Unknown model '{request.model}'",
                [Attempt(request.model, "?", "unknown_model")],
                budget_blocked=False,
            )
        # An explicitly chosen model is used as-is: no silent switch to another model.
        return [spec]

    async def complete(self, request: GatewayRequest) -> GatewayResult:
        attempts: list[Attempt] = []
        prompt_text = request.system + "\n".join(m.content for m in request.messages)
        est_prompt = estimate_tokens(prompt_text)
        unavailable: set[str] = set()  # providers that were unreachable during this request

        for spec in self.candidates(request):
            if spec.provider in unavailable:
                attempts.append(Attempt(spec.id, spec.provider, "skipped", "provider unreachable"))
                continue
            provider = self.providers.get(spec.provider)
            if provider is None or not provider.is_configured():
                attempts.append(Attempt(spec.id, spec.provider, "not_configured"))
                continue
            try:
                reservation = await self.guard.reserve(
                    user_id=request.user_id,
                    spec=spec,
                    estimated_prompt_tokens=est_prompt,
                    max_output_tokens=request.max_tokens,
                    agent_id=request.agent_id,
                    execution_id=request.execution_id,
                    workflow_run_id=request.workflow_run_id,
                )
            except BudgetDenied as denied:
                attempts.append(Attempt(spec.id, spec.provider, "budget_denied", denied.reason))
                log.info("gateway.budget_denied", model=spec.id, code=denied.code)
                continue

            started = time.perf_counter()
            try:
                response = await provider.complete(
                    ProviderRequest(
                        model=spec.provider_model,
                        system=request.system,
                        messages=request.messages,
                        max_tokens=request.max_tokens,
                        temperature=request.temperature,
                    )
                )
            except ProviderError as exc:
                latency = int((time.perf_counter() - started) * 1000)
                if exc.prompt_tokens or exc.completion_tokens:
                    await self.guard.settle(
                        reservation,
                        spec=spec,
                        prompt_tokens=exc.prompt_tokens,
                        completion_tokens=exc.completion_tokens,
                        latency_ms=latency,
                        error=str(exc),
                    )
                else:
                    await self.guard.release(reservation, latency_ms=latency, error=str(exc))
                if exc.kind == "unavailable":
                    unavailable.add(spec.provider)
                attempts.append(
                    Attempt(spec.id, spec.provider, "provider_error", str(exc), latency)
                )
                log.warning("gateway.provider_error", model=spec.id, kind=exc.kind, error=str(exc))
                continue
            except Exception as exc:  # never leave a reservation dangling
                latency = int((time.perf_counter() - started) * 1000)
                await self.guard.release(reservation, latency_ms=latency, error=repr(exc))
                raise

            latency = int((time.perf_counter() - started) * 1000)
            prompt_tokens = response.prompt_tokens or est_prompt
            completion_tokens = response.completion_tokens or estimate_tokens(response.text)
            cost = await self.guard.settle(
                reservation,
                spec=spec,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                latency_ms=latency,
            )
            attempts.append(Attempt(spec.id, spec.provider, "ok", latency_ms=latency))
            log.info(
                "gateway.call_ok",
                model=spec.id,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost_usd=str(cost),
                latency_ms=latency,
            )
            return GatewayResult(
                text=response.text,
                model=spec.id,
                provider=spec.provider,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost_usd=cost,
                latency_ms=latency,
                is_demo=spec.provider == "demo",
                attempts=attempts,
            )

        budget_blocked = any(a.outcome == "budget_denied" for a in attempts) and not any(
            a.outcome == "provider_error" for a in attempts
        )
        summary = (
            "; ".join(
                f"{a.model}: {a.outcome}" + (f" ({a.detail})" if a.detail else "") for a in attempts
            )
            or "no candidate models"
        )
        raise GatewayError(
            f"No model could complete the request. {summary}",
            attempts,
            budget_blocked=budget_blocked,
        )

    async def provider_health(self) -> list[dict]:
        return [await p.health() for p in self.providers.values()]
