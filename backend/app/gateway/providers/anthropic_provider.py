"""Anthropic Claude provider using the official `anthropic` SDK.

Server-side model fallbacks are deliberately NOT enabled: a fallback model can carry a
different price than the one the budget guard reserved for, which would let spending
bypass the configured limits. Refusals are surfaced as a provider error instead, and the
gateway decides what to try next (subject to the same budget checks).
"""

from __future__ import annotations

import anthropic

from app.gateway.base import Provider, ProviderError, ProviderRequest, ProviderResponse


class AnthropicProvider(Provider):
    name = "anthropic"
    is_paid = True

    def __init__(self, api_key: str | None, timeout: float = 120.0, client=None) -> None:
        self._api_key = api_key
        self._timeout = timeout
        self._client = client  # injectable for tests

    def is_configured(self) -> bool:
        return bool(self._api_key) or self._client is not None

    def _get_client(self) -> anthropic.AsyncAnthropic:
        if self._client is None:
            # max_retries=0: the gateway owns retry/fallback so every attempt is budgeted.
            self._client = anthropic.AsyncAnthropic(
                api_key=self._api_key, timeout=self._timeout, max_retries=0
            )
        return self._client

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        if not self.is_configured():
            raise ProviderError("anthropic is not configured", kind="not_configured")
        client = self._get_client()
        try:
            message = await client.messages.create(
                model=request.model,
                max_tokens=request.max_tokens,
                system=request.system,
                messages=[{"role": m.role, "content": m.content} for m in request.messages],
            )
        except anthropic.NotFoundError as exc:
            raise ProviderError(f"anthropic model not found: {request.model}") from exc
        except anthropic.RateLimitError as exc:
            raise ProviderError(
                "anthropic rate limited", retryable=True, kind="rate_limited"
            ) from exc
        except anthropic.AuthenticationError as exc:
            raise ProviderError("anthropic authentication failed", kind="auth") from exc
        except anthropic.APIStatusError as exc:
            raise ProviderError(
                f"anthropic returned HTTP {exc.status_code}", retryable=exc.status_code >= 500
            ) from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderError(
                "anthropic unreachable", retryable=True, kind="unavailable"
            ) from exc

        usage = message.usage
        if message.stop_reason == "refusal":
            raise ProviderError(
                "anthropic declined the request (refusal)",
                kind="refusal",
                prompt_tokens=int(usage.input_tokens or 0),
                completion_tokens=int(usage.output_tokens or 0),
            )
        text = "".join(
            getattr(block, "text", "") for block in message.content if block.type == "text"
        )
        return ProviderResponse(
            text=text,
            prompt_tokens=int(usage.input_tokens or 0),
            completion_tokens=int(usage.output_tokens or 0),
            finish_reason=message.stop_reason,
            raw_model=message.model,
        )
