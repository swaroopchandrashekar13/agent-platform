"""The model gateway: routing, provider fallback, budget enforcement and usage accounting."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.control.notifications import notify
from app.control.settings import Controls, RoutingPrefs, load_controls
from app.core import telemetry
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
from app.gateway.router import blocked_by_prefs, plan_route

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
    def __init__(
        self,
        message: str,
        attempts: list[Attempt],
        *,
        budget_blocked: bool,
        halted: bool = False,
    ) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.budget_blocked = budget_blocked
        self.halted = halted


@dataclass
class _Breaker:
    failures: int = 0
    open_until: float = 0.0


class CircuitBreaker:
    """Skip a model for a cool-down after repeated provider errors (per process)."""

    def __init__(self, threshold: int = 3, cooldown_seconds: float = 60.0, clock=time.monotonic):
        self.threshold = max(1, threshold)
        self.cooldown = cooldown_seconds
        self.clock = clock
        self._state: dict[str, _Breaker] = {}

    def is_open(self, model_id: str) -> bool:
        b = self._state.get(model_id)
        return b is not None and b.open_until > self.clock()

    def record_failure(self, model_id: str) -> None:
        b = self._state.setdefault(model_id, _Breaker())
        b.failures += 1
        if b.failures >= self.threshold:
            b.open_until = self.clock() + self.cooldown

    def record_success(self, model_id: str) -> None:
        self._state.pop(model_id, None)

    def snapshot(self) -> dict[str, dict]:
        now = self.clock()
        return {
            k: {"consecutive_failures": b.failures, "open": b.open_until > now}
            for k, b in self._state.items()
        }


class ModelGateway:
    def __init__(
        self,
        *,
        catalog: ModelCatalog,
        providers: dict[str, Provider],
        guard: BudgetGuard,
        demo_enabled: bool,
        breaker: CircuitBreaker | None = None,
        health_cache_seconds: float = 0.0,
    ) -> None:
        self.catalog = catalog
        self.providers = providers
        self.guard = guard
        self.demo_enabled = demo_enabled
        self.breaker = breaker or CircuitBreaker()
        # Provider health is shown on every dashboard load; checking each provider over the
        # network every time is slow, so the answer is kept for a few seconds.
        self.health_cache_seconds = health_cache_seconds
        self._health: tuple[float, list[dict]] | None = None
        self._health_lock = asyncio.Lock()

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
            breaker=CircuitBreaker(
                settings.circuit_breaker_failures, settings.circuit_breaker_cooldown_seconds
            ),
            health_cache_seconds=settings.provider_health_cache_seconds,
        )

    def candidates(
        self, request: GatewayRequest, prefs: RoutingPrefs | None = None
    ) -> list[ModelSpec]:
        prefs = prefs or RoutingPrefs()
        if request.model == "auto":
            return plan_route(
                self.catalog, request.task_type, include_demo=self.demo_enabled, prefs=prefs
            ).candidates
        spec = self.catalog.get(request.model)
        if spec is None:
            raise GatewayError(
                f"Unknown model '{request.model}'",
                [Attempt(request.model, "?", "unknown_model")],
                budget_blocked=False,
            )
        reason = blocked_by_prefs(spec, prefs)
        if reason:
            raise GatewayError(
                f"Model '{spec.id}' is {reason}.",
                [Attempt(spec.id, spec.provider, "skipped", reason)],
                budget_blocked=False,
            )
        # An explicitly chosen model is used as-is: no silent switch to another model.
        return [spec]

    async def controls(self, user_id: uuid.UUID) -> Controls:
        async with self.guard.sessionmaker() as session:
            return await load_controls(session, user_id)

    async def complete(self, request: GatewayRequest) -> GatewayResult:
        with telemetry.span(
            "gateway.complete",
            **{
                "traceforge.task_type": request.task_type,
                "traceforge.model.requested": request.model,
                "traceforge.agent.id": request.agent_id,
                "traceforge.run.id": request.workflow_run_id,
                "traceforge.execution.id": request.execution_id,
            },
        ) as current:
            try:
                result = await self._complete_checked(request)
            except GatewayError as exc:
                _record_attempts(exc.attempts)
                outcome = (
                    "halted" if exc.halted else "budget_blocked" if exc.budget_blocked else "failed"
                )
                telemetry.set_attributes(
                    current,
                    **{"traceforge.outcome": outcome, "traceforge.attempts": len(exc.attempts)},
                )
                telemetry.mark_error(current, outcome)
                raise
            _record_attempts(result.attempts)
            attrs = {"model": result.model, "provider": result.provider}
            telemetry.record(
                telemetry.model_tokens, result.prompt_tokens, direction="input", **attrs
            )
            telemetry.record(
                telemetry.model_tokens, result.completion_tokens, direction="output", **attrs
            )
            telemetry.record(telemetry.model_cost, float(result.cost_usd), **attrs)
            telemetry.model_latency.record(result.latency_ms, attrs)
            telemetry.set_attributes(
                current,
                **{
                    "gen_ai.response.model": result.model,
                    "gen_ai.provider.name": result.provider,
                    "gen_ai.usage.input_tokens": result.prompt_tokens,
                    "gen_ai.usage.output_tokens": result.completion_tokens,
                    "traceforge.cost_usd": float(result.cost_usd),
                    "traceforge.demo": result.is_demo,
                    "traceforge.attempts": len(result.attempts),
                    "traceforge.outcome": "ok",
                },
            )
            return result

    async def _complete_checked(self, request: GatewayRequest) -> GatewayResult:
        controls = await self.controls(request.user_id)
        if controls.halted_reason:
            raise GatewayError(
                f"Stopped: {controls.halted_reason} Resume agents to continue.",
                [],
                budget_blocked=False,
                halted=True,
            )
        try:
            return await self._complete(request, controls.prefs)
        except GatewayError as exc:
            if exc.budget_blocked:
                await self._notify_budget_blocked(request, exc)
            raise

    async def _notify_budget_blocked(self, request: GatewayRequest, exc: GatewayError) -> None:
        detail = next((a.detail for a in exc.attempts if a.outcome == "budget_denied"), "")
        day = time.strftime("%Y-%m-%d", time.gmtime())
        async with self.guard.sessionmaker() as session, session.begin():
            await notify(
                session,
                request.user_id,
                kind="budget_blocked",
                severity="warning",
                title="A spending limit paused an agent",
                body=detail or "A model call was blocked by your budget settings.",
                link=f"/runs/{request.workflow_run_id}" if request.workflow_run_id else "/costs",
                dedupe_key=f"blocked:{day}:{request.workflow_run_id or request.agent_id}",
            )

    async def _complete(self, request: GatewayRequest, prefs: RoutingPrefs) -> GatewayResult:
        attempts: list[Attempt] = []
        prompt_text = request.system + "\n".join(m.content for m in request.messages)
        est_prompt = estimate_tokens(prompt_text)
        unavailable: set[str] = set()  # providers that were unreachable during this request

        for spec in self.candidates(request, prefs):
            if spec.provider in unavailable:
                attempts.append(Attempt(spec.id, spec.provider, "skipped", "provider unreachable"))
                continue
            if self.breaker.is_open(spec.id):
                attempts.append(
                    Attempt(spec.id, spec.provider, "skipped", "circuit open after repeated errors")
                )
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
                self.breaker.record_failure(spec.id)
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
            self.breaker.record_success(spec.id)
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
        if self.health_cache_seconds <= 0:
            return await self._check_providers()
        async with self._health_lock:
            now = time.monotonic()
            if self._health is None or now - self._health[0] > self.health_cache_seconds:
                self._health = (now, await self._check_providers())
            return self._health[1]

    async def _check_providers(self) -> list[dict]:
        # Checked side by side, so one slow provider does not add up with the others.
        return list(await asyncio.gather(*(p.health() for p in self.providers.values())))


def _record_attempts(attempts: list[Attempt]) -> None:
    for a in attempts:
        telemetry.record(
            telemetry.model_calls, model=a.model, provider=a.provider, outcome=a.outcome
        )
