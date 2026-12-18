"""A scripted local model for workflow tests.

It stands in for the Ollama provider, so the gateway, budget guard and usage ledger all run
for real; only the model's text is scripted. Each call is attributed to a workflow step by the
"Your step: <title>" line the engine puts in every step input.
"""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from collections.abc import Awaitable, Callable

from app.gateway.base import Provider, ProviderError, ProviderRequest, ProviderResponse
from app.gateway.budget import BudgetGuard
from app.gateway.gateway import ModelGateway
from app.gateway.providers.anthropic_provider import AnthropicProvider
from app.gateway.providers.demo import DemoProvider
from app.gateway.registry import ModelCatalog

Script = Callable[[str, ProviderRequest], Awaitable[str] | str]

STEP_LINE = re.compile(r"Your step: (.+)")


def step_title(request: ProviderRequest) -> str:
    for message in request.messages:
        m = STEP_LINE.search(message.content)
        if m:
            return m.group(1).strip()
    return "(no step)"


class ScriptedProvider(Provider):
    name = "ollama"
    is_paid = False

    def __init__(self, script: Script | None = None, delay: float = 0.0) -> None:
        self.script = script
        self.delay = delay
        self.calls: Counter[str] = Counter()
        self.requests: list[ProviderRequest] = []
        self.active = 0
        self.max_active = 0
        self.started = asyncio.Event()

    def is_configured(self) -> bool:
        return True

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        title = step_title(request)
        self.calls[title] += 1
        self.requests.append(request)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        self.started.set()
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            text = self.script(title, request) if self.script else f"## Summary\nOutput of {title}."
            if asyncio.iscoroutine(text):
                text = await text
        finally:
            self.active -= 1
        return ProviderResponse(text=text, prompt_tokens=100, completion_tokens=50)


def scripted_gateway(
    sessionmaker,
    provider: ScriptedProvider,
    *,
    demo: bool = False,
    anthropic_client=None,
    paid_global: bool = False,
) -> ModelGateway:
    return ModelGateway(
        catalog=ModelCatalog.load(),
        providers={
            "demo": DemoProvider(enabled=demo),
            "ollama": provider,
            "anthropic": AnthropicProvider(None, client=anthropic_client)
            if anthropic_client
            else AnthropicProvider(None),
        },
        guard=BudgetGuard(sessionmaker, paid_globally_enabled=paid_global),
        demo_enabled=demo,
    )


def fail(message: str = "model crashed") -> ProviderError:
    # "unavailable" stops the gateway trying other models from the same provider in this call,
    # so the step sees one failed attempt per call.
    return ProviderError(message, kind="unavailable")
