"""Schemas for approvals, notifications, controls, security records, tools and costs."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID | None
    step_key: str | None
    agent_id: uuid.UUID | None
    kind: str
    status: str
    risk: str
    title: str
    summary: str
    tool_name: str | None
    payload: dict
    edited_payload: dict | None
    response_note: str | None
    decided_at: datetime | None
    created_at: datetime
    agent_name: str | None = None
    workflow_name: str | None = None


class ApprovalDecision(BaseModel):
    # step_output: {"output": "..."}; tool_call: {"args": {...}}
    edited_payload: dict[str, Any] | None = None
    note: str | None = Field(default=None, max_length=2000)


class RevisionRequest(BaseModel):
    feedback: str = Field(min_length=3, max_length=4000)


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    severity: str
    title: str
    body: str
    link: str | None
    read_at: datetime | None
    created_at: datetime


class NotificationList(BaseModel):
    unread: int
    items: list[NotificationOut]


class StopAllRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class GlobalHaltRequest(BaseModel):
    on: bool
    reason: str | None = Field(default=None, max_length=500)


class ControlStatus(BaseModel):
    agents_halted: bool
    halted_at: datetime | None
    halt_reason: str | None
    global_halt: bool
    global_halt_reason: str | None
    pending_approvals: int
    open_runs: int
    unread_notifications: int


class ControlSettings(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    local_only: bool
    blocked_providers: list[str]
    blocked_models: list[str]
    preferred_models: dict[str, str]
    alert_thresholds: list[int]


class ControlSettingsUpdate(BaseModel):
    local_only: bool | None = None
    blocked_providers: list[str] | None = Field(default=None, max_length=20)
    blocked_models: list[str] | None = Field(default=None, max_length=100)
    preferred_models: dict[str, str] | None = None
    alert_thresholds: list[int] | None = Field(default=None, min_length=1, max_length=5)

    @field_validator("alert_thresholds")
    @classmethod
    def _thresholds(cls, v: list[int] | None) -> list[int] | None:
        if v is None:
            return v
        if any(t < 1 or t > 100 for t in v):
            raise ValueError("thresholds are percentages from 1 to 100")
        return sorted(set(v))


class RouteCandidate(BaseModel):
    model: str
    provider: str
    is_paid: bool
    usable_now: bool
    note: str | None = None


class RoutePreview(BaseModel):
    task_type: str
    preferred: str | None
    candidates: list[RouteCandidate]
    excluded: list[dict[str, str]]


class ModelStat(BaseModel):
    model: str
    provider: str
    calls: int
    failures: int
    error_rate: float
    avg_latency_ms: int | None
    p50_latency_ms: int | None
    p95_latency_ms: int | None
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal
    circuit_open: bool


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: uuid.UUID | None
    action: str
    outcome: str
    target_type: str | None
    target_id: str | None
    detail: dict
    ip: str | None
    created_at: datetime


class SessionOut(BaseModel):
    family_id: uuid.UUID
    started_at: datetime
    last_used_at: datetime | None
    expires_at: datetime
    ip: str | None
    user_agent: str | None
    current: bool


class SecretCreate(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,79}$")
    value: str = Field(min_length=1, max_length=20000)
    kind: str = Field(default="api_key", pattern=r"^(api_key|oauth_token|password|other)$")
    description: str = Field(default="", max_length=500)


class SecretUpdate(BaseModel):
    value: str = Field(min_length=1, max_length=20000)


class SecretOut(BaseModel):
    """Never includes the value."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    kind: str
    description: str
    created_at: datetime
    updated_at: datetime
    last_used_at: datetime | None


class ToolOut(BaseModel):
    name: str
    description: str
    permission: str
    input_schema: dict
    output: str
    auth: str
    rate_limit_per_minute: int
    timeout_seconds: float
    always_needs_approval: bool
    enabled: bool
    disabled_reason: str | None


class ToolCallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    agent_id: uuid.UUID | None
    run_id: uuid.UUID | None
    step_key: str | None
    tool: str
    status: str
    args: dict
    output: str | None
    error: str | None
    approval_id: uuid.UUID | None
    duration_ms: int | None
    created_at: datetime
    completed_at: datetime | None


class CostBucket(BaseModel):
    key: str
    label: str | None = None
    calls: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal


class AgentBudgetUse(BaseModel):
    agent_id: uuid.UUID
    name: str
    spent_this_month_usd: Decimal
    limit_usd: Decimal
    used_pct: float


class CostForecast(BaseModel):
    spent_today_usd: Decimal
    spent_this_month_usd: Decimal
    daily_limit_usd: Decimal
    monthly_limit_usd: Decimal
    avg_daily_last_7_usd: Decimal
    projected_month_usd: Decimal
    status: str  # on_track | at_risk | over_limit | no_spend
    days_until_monthly_limit: float | None
    note: str


class CostOverview(BaseModel):
    days: int
    total_cost_usd: Decimal
    total_calls: int
    failed_calls: int
    demo_calls: int
    free_calls: int
    paid_calls: int
    prompt_tokens: int
    completion_tokens: int
    forecast: CostForecast
    by_day: list[CostBucket]
    by_model: list[CostBucket]
    by_provider: list[CostBucket]
    by_agent: list[CostBucket]
    by_workflow: list[CostBucket]
    agent_budgets: list[AgentBudgetUse]
