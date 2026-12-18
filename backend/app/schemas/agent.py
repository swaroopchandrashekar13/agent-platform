from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.gateway.router import TASK_TYPES
from app.models import AgentStatus


def _check_tools(v: list[str]) -> list[str]:
    from app.tools.registry import get_registry

    unknown = sorted(set(v) - get_registry().names())
    if unknown:
        raise ValueError(f"unknown tools: {unknown}")
    return sorted(set(v))


class AgentBase(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    role: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=4000)
    department: str = Field(default="General", max_length=120)
    model: str = Field(default="auto", max_length=200)
    task_type: str = "general"
    system_prompt: str = Field(min_length=1, max_length=20000)
    tools: list[str] = Field(default_factory=list, max_length=50)
    memory_enabled: bool = False
    max_iterations: int = Field(default=5, ge=1, le=50)
    budget_limit_usd: Decimal = Field(default=Decimal("0.50"), ge=0, le=Decimal("1000"))
    approval_required: bool = True
    status: AgentStatus = AgentStatus.active

    @field_validator("task_type")
    @classmethod
    def _task_type(cls, v: str) -> str:
        if v not in TASK_TYPES:
            raise ValueError(f"task_type must be one of {sorted(TASK_TYPES)}")
        return v

    @field_validator("tools")
    @classmethod
    def _tools(cls, v: list[str]) -> list[str]:
        return _check_tools(v)


class AgentCreate(AgentBase):
    pass


class AgentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    role: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    department: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=200)
    task_type: str | None = None
    system_prompt: str | None = Field(default=None, min_length=1, max_length=20000)
    tools: list[str] | None = Field(default=None, max_length=50)
    memory_enabled: bool | None = None
    max_iterations: int | None = Field(default=None, ge=1, le=50)
    budget_limit_usd: Decimal | None = Field(default=None, ge=0, le=Decimal("1000"))
    approval_required: bool | None = None
    status: AgentStatus | None = None

    @field_validator("task_type")
    @classmethod
    def _task_type(cls, v: str | None) -> str | None:
        if v is not None and v not in TASK_TYPES:
            raise ValueError(f"task_type must be one of {sorted(TASK_TYPES)}")
        return v

    @field_validator("tools")
    @classmethod
    def _tools(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _check_tools(v)


class AgentOut(AgentBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    template_key: str | None
    created_at: datetime
    updated_at: datetime


class AgentRunRequest(BaseModel):
    input: str = Field(min_length=1, max_length=50000)


class TemplateOut(BaseModel):
    key: str
    name: str
    role: str
    department: str
    description: str
    task_type: str
    tools: list[str] = []
