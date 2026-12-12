"""Provider interface shared by every model backend."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class ProviderRequest:
    model: str  # the provider's own model name, e.g. "llama3.2"
    system: str
    messages: list[ChatMessage]
    max_tokens: int
    temperature: float | None = None


@dataclass(frozen=True)
class ProviderResponse:
    text: str
    prompt_tokens: int
    completion_tokens: int
    finish_reason: str | None = None
    raw_model: str | None = None
    extra: dict = field(default_factory=dict)


class ProviderError(Exception):
    """A provider call failed. `retryable` hints whether another attempt could help."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        kind: str = "error",
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.kind = kind
        # Tokens the provider billed even though the call failed (e.g. a refusal).
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens


class Provider(ABC):
    name: str
    is_paid: bool = False

    @abstractmethod
    def is_configured(self) -> bool:
        """True when credentials/endpoints needed to make a call are present."""

    @abstractmethod
    async def complete(self, request: ProviderRequest) -> ProviderResponse: ...

    async def health(self) -> dict:
        return {"provider": self.name, "configured": self.is_configured()}


def estimate_tokens(text: str) -> int:
    """Cheap, conservative token estimate (about 4 characters per token, rounded up)."""
    return max(1, (len(text) + 3) // 4)
