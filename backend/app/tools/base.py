"""Tool contract. Every tool declares its schema, permission level, auth and limits."""

from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass, field
from typing import Any, ClassVar

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession


class Permission(enum.StrEnum):
    read = "read"  # reads public or the user's own data; no side effects
    write = "write"  # changes data inside TraceForge only
    external = "external"  # acts outside TraceForge (send, publish, submit, pay): always approved


class ToolError(Exception):
    """A tool failed in an expected way (bad input, remote error). Safe to show the user."""


@dataclass
class ToolContext:
    session: AsyncSession
    user_id: uuid.UUID
    agent_id: uuid.UUID | None
    run_id: uuid.UUID | None
    step_key: str | None


@dataclass
class ToolResult:
    text: str
    data: dict[str, Any] = field(default_factory=dict)
    # Content from outside the platform is untrusted and is handed on as data, never as
    # instructions.
    untrusted: bool = True


class Tool:
    name: ClassVar[str]
    description: ClassVar[str]
    permission: ClassVar[Permission]
    input_model: ClassVar[type[BaseModel]]
    output_description: ClassVar[str] = "Text"
    # "none", or "secret:<name>": a credential read from the user's vault, server-side only.
    auth: ClassVar[str] = "none"
    rate_limit_per_minute: ClassVar[int] = 30
    timeout_seconds: ClassVar[float] = 30.0
    # A tool can be registered but switched off for the deployment (for example publishing).
    enabled: ClassVar[bool] = True
    disabled_reason: ClassVar[str | None] = None

    async def run(self, ctx: ToolContext, args: BaseModel) -> ToolResult:  # pragma: no cover
        raise NotImplementedError

    def approval_summary(self, args: BaseModel) -> str:
        return f"{self.name} with {args.model_dump_json()}"

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "permission": self.permission.value,
            "input_schema": self.input_model.model_json_schema(),
            "output": self.output_description,
            "auth": self.auth,
            "rate_limit_per_minute": self.rate_limit_per_minute,
            "timeout_seconds": self.timeout_seconds,
            "always_needs_approval": self.permission == Permission.external,
            "enabled": self.enabled,
            "disabled_reason": self.disabled_reason,
        }
