"""OpenAI-compatible chat completions provider (OpenRouter, vLLM, LM Studio, etc.)."""

from __future__ import annotations

import httpx

from app.gateway.base import Provider, ProviderError, ProviderRequest, ProviderResponse


class OpenAICompatibleProvider(Provider):
    def __init__(
        self,
        name: str,
        base_url: str | None,
        api_key: str | None,
        *,
        is_paid: bool = True,
        timeout: float = 120.0,
        transport=None,
    ) -> None:
        self.name = name
        self.base_url = (base_url or "").rstrip("/")
        self._api_key = api_key
        self.is_paid = is_paid
        self._timeout = timeout
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self.base_url and self._api_key)

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        if not self.is_configured():
            raise ProviderError(f"{self.name} is not configured", kind="not_configured")
        messages = [{"role": "system", "content": request.system}] if request.system else []
        messages += [{"role": m.role, "content": m.content} for m in request.messages]
        payload: dict = {
            "model": request.model,
            "messages": messages,
            "max_tokens": request.max_tokens,
        }
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        headers = {"Authorization": f"Bearer {self._api_key}"}
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url, timeout=self._timeout, transport=self._transport
            ) as client:
                resp = await client.post("/chat/completions", json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"{self.name} unreachable: {exc.__class__.__name__}",
                retryable=True,
                kind="unavailable",
            ) from exc
        if resp.status_code == 429:
            raise ProviderError(f"{self.name} rate limited", retryable=True, kind="rate_limited")
        if resp.status_code >= 400:
            raise ProviderError(
                f"{self.name} returned HTTP {resp.status_code}",
                retryable=resp.status_code >= 500,
            )
        data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        usage = data.get("usage") or {}
        return ProviderResponse(
            text=(choice.get("message") or {}).get("content") or "",
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            finish_reason=choice.get("finish_reason"),
            raw_model=data.get("model"),
        )
