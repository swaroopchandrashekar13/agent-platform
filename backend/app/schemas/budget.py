from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class BudgetPolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    monthly_limit_usd: Decimal
    daily_limit_usd: Decimal
    paid_calls_enabled: bool
    max_tokens_per_request: int
    provider_monthly_limits: dict[str, str]
    model_monthly_limits: dict[str, str]


class BudgetPolicyUpdate(BaseModel):
    monthly_limit_usd: Decimal | None = Field(default=None, ge=0, le=Decimal("100000"))
    daily_limit_usd: Decimal | None = Field(default=None, ge=0, le=Decimal("100000"))
    paid_calls_enabled: bool | None = None
    max_tokens_per_request: int | None = Field(default=None, ge=16, le=128000)
    provider_monthly_limits: dict[str, Decimal] | None = None
    model_monthly_limits: dict[str, Decimal] | None = None


class BudgetStatus(BaseModel):
    policy: BudgetPolicyOut
    paid_calls_enabled_globally: bool
    spent_today_usd: Decimal
    spent_this_month_usd: Decimal
    remaining_today_usd: Decimal
    remaining_this_month_usd: Decimal
    projected_month_usd: Decimal  # naive linear forecast from month-to-date spend


class ModelOut(BaseModel):
    id: str
    provider: str
    display_name: str
    tier: str
    is_paid: bool
    input_per_mtok: Decimal
    output_per_mtok: Decimal
    strengths: list[str]
    context_window: int
    provider_configured: bool
    usable_now: bool
    blocked_reason: str | None = None


class UsageBucket(BaseModel):
    key: str
    calls: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: Decimal


class UsageSummary(BaseModel):
    days: int
    by_day: list[UsageBucket]
    by_model: list[UsageBucket]
    by_agent: list[UsageBucket]
    total_cost_usd: Decimal
    total_calls: int
    failed_calls: int
