"""Ollama (local, free) provider using its native /api/chat endpoint."""

from __future__ import annotations

import httpx

from app.gateway.base import Provider, ProviderError, ProviderRequest, ProviderResponse


class OllamaProvider(Provider):
    name = "ollama"
    is_paid = False

    def __init__(self, base_url: str, timeout: float = 120.0, transport=None) -> None:
        self.base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._transport = transport  # injectable for tests

    def is_configured(self) -> bool:
        return bool(self.base_url)

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url, timeout=self._timeout, transport=self._transport
        )

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        messages = [{"role": "system", "content": request.system}] if request.system else []
        messages += [{"role": m.role, "content": m.content} for m in request.messages]
        options: dict = {"num_predict": request.max_tokens}
        if request.temperature is not None:
            options["temperature"] = request.temperature
        payload = {
            "model": request.model,
            "messages": messages,
            "stream": False,
            "options": options,
        }
        try:
            async with self._client() as client:
                resp = await client.post("/api/chat", json=payload)
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Ollama unreachable at {self.base_url}: {exc.__class__.__name__}",
                retryable=True,
                kind="unavailable",
            ) from exc
        if resp.status_code == 404:
            raise ProviderError(
                f"Ollama model '{request.model}' is not pulled (run: ollama pull {request.model})",
                kind="model_missing",
            )
        if resp.status_code >= 400:
            raise ProviderError(
                f"Ollama returned HTTP {resp.status_code}", retryable=resp.status_code >= 500
            )
        data = resp.json()
        return ProviderResponse(
            text=(data.get("message") or {}).get("content", ""),
            prompt_tokens=int(data.get("prompt_eval_count") or 0),
            completion_tokens=int(data.get("eval_count") or 0),
            finish_reason=data.get("done_reason"),
            raw_model=data.get("model"),
        )

    async def health(self) -> dict:
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url, timeout=3.0, transport=self._transport
            ) as client:
                resp = await client.get("/api/tags")
            models = [m.get("name") for m in resp.json().get("models", [])]
            return {"provider": self.name, "configured": True, "reachable": True, "models": models}
        except Exception as exc:  # noqa: BLE001 - health must never raise
            return {
                "provider": self.name,
                "configured": True,
                "reachable": False,
                "error": exc.__class__.__name__,
            }
