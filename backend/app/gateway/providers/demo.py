"""Offline demo provider.

Produces a deterministic, clearly labelled response WITHOUT any language model. It exists so
the platform can be exercised end to end on a machine with no model installed. Every response
starts with DEMO_BANNER and executions record `is_demo_output = true`.
"""

from __future__ import annotations

import re

from app.gateway.base import Provider, ProviderRequest, ProviderResponse, estimate_tokens

DEMO_BANNER = (
    "[DEMO OUTPUT - produced offline by the TraceForge demo provider, not by an AI model. "
    "Install Ollama or enable a provider for real results.]"
)


class DemoProvider(Provider):
    name = "demo"
    is_paid = False

    def __init__(self, enabled: bool = True) -> None:
        self._enabled = enabled

    def is_configured(self) -> bool:
        return self._enabled

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        user_text = request.messages[-1].content if request.messages else ""
        user_text = re.sub(r"</?task_input>", "", user_text).strip()
        words = re.findall(r"\w+", user_text)
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", user_text) if s.strip()]
        lead = sentences[:3] or [user_text[:200]]
        body = "\n".join(
            [
                DEMO_BANNER,
                "",
                f"Input received: {len(words)} words, {len(sentences)} sentences.",
                "First sentences of the input:",
                *[f"- {s[:240]}" for s in lead],
            ]
        )
        prompt_text = request.system + "".join(m.content for m in request.messages)
        return ProviderResponse(
            text=body,
            prompt_tokens=estimate_tokens(prompt_text),
            completion_tokens=estimate_tokens(body),
            finish_reason="demo",
            raw_model="demo-offline",
        )
