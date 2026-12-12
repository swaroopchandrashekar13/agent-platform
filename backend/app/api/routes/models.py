from __future__ import annotations

import calendar
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Query
from sqlalchemy import case, func, select

from app.api.deps import CurrentUser, GatewayDep, SessionDep
from app.core.config import get_settings
from app.gateway.budget import _period_starts, get_or_create_policy, spend_since
from app.models import Agent, UsageRecord, UsageStatus
from app.schemas.budget import (
    BudgetPolicyOut,
    BudgetPolicyUpdate,
    BudgetStatus,
    ModelOut,
    UsageBucket,
    UsageSummary,
)

router = APIRouter(tags=["models & budget"])


@router.get("/models", response_model=list[ModelOut])
async def list_models(
    user: CurrentUser, session: SessionDep, gateway: GatewayDep
) -> list[ModelOut]:
    policy = await get_or_create_policy(session, user.id)
    await session.commit()
    paid_global = get_settings().paid_calls_enabled
    out = []
    for spec in gateway.catalog.all():
        provider = gateway.providers.get(spec.provider)
        configured = bool(provider and provider.is_configured())
        reason = None
        if not configured:
            reason = "Provider not configured"
        elif spec.is_paid and not paid_global:
            reason = "Paid calls disabled for this deployment"
        elif spec.is_paid and not policy.paid_calls_enabled:
            reason = "Paid calls disabled in your budget settings"
        out.append(
            ModelOut(
                id=spec.id,
                provider=spec.provider,
                display_name=spec.display_name,
                tier=spec.tier,
                is_paid=spec.is_paid,
                input_per_mtok=spec.input_per_mtok,
                output_per_mtok=spec.output_per_mtok,
                strengths=sorted(spec.strengths),
                context_window=spec.context_window,
                provider_configured=configured,
                usable_now=reason is None,
                blocked_reason=reason,
            )
        )
    return out


@router.get("/providers/health")
async def providers_health(_: CurrentUser, gateway: GatewayDep) -> list[dict]:
    return await gateway.provider_health()


async def _budget_status(session, user) -> BudgetStatus:
    policy = await get_or_create_policy(session, user.id)
    now = datetime.now(UTC)
    day_start, month_start = _period_starts(now)
    today = await spend_since(session, user.id, day_start)
    month = await spend_since(session, user.id, month_start)
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    elapsed_days = Decimal(max((now - month_start).total_seconds() / 86400, 1 / 24))
    projected = (month / elapsed_days * days_in_month).quantize(Decimal("0.0001"))
    return BudgetStatus(
        policy=BudgetPolicyOut.model_validate(policy),
        paid_calls_enabled_globally=get_settings().paid_calls_enabled,
        spent_today_usd=today,
        spent_this_month_usd=month,
        remaining_today_usd=max(policy.daily_limit_usd - today, Decimal(0)),
        remaining_this_month_usd=max(policy.monthly_limit_usd - month, Decimal(0)),
        projected_month_usd=projected,
    )


@router.get("/budget", response_model=BudgetStatus)
async def get_budget(user: CurrentUser, session: SessionDep) -> BudgetStatus:
    status = await _budget_status(session, user)
    await session.commit()
    return status


@router.put("/budget", response_model=BudgetStatus)
async def update_budget(
    body: BudgetPolicyUpdate, user: CurrentUser, session: SessionDep
) -> BudgetStatus:
    policy = await get_or_create_policy(session, user.id)
    for field, value in body.model_dump(exclude_unset=True).items():
        if field.endswith("_monthly_limits") and value is not None:
            value = {k: str(v) for k, v in value.items()}
        setattr(policy, field, value)
    await session.commit()
    return await _budget_status(session, user)


@router.get("/usage/summary", response_model=UsageSummary)
async def usage_summary(
    user: CurrentUser, session: SessionDep, days: int = Query(default=30, ge=1, le=365)
) -> UsageSummary:
    since = datetime.now(UTC) - timedelta(days=days)
    base = (UsageRecord.user_id == user.id, UsageRecord.created_at >= since)
    counted = UsageRecord.status != UsageStatus.failed

    async def bucket(key_expr, extra_join=None) -> list[UsageBucket]:
        stmt = select(
            key_expr.label("key"),
            func.count(UsageRecord.id),
            func.coalesce(func.sum(UsageRecord.prompt_tokens), 0),
            func.coalesce(func.sum(UsageRecord.completion_tokens), 0),
            func.coalesce(func.sum(UsageRecord.cost_usd), 0),
        ).where(*base, counted)
        if extra_join is not None:
            stmt = stmt.outerjoin(*extra_join)
        stmt = stmt.group_by(key_expr).order_by(key_expr)
        return [
            UsageBucket(key=str(k), calls=c, prompt_tokens=p, completion_tokens=o, cost_usd=cost)
            for k, c, p, o, cost in (await session.execute(stmt)).all()
        ]

    by_day = await bucket(
        func.to_char(func.date_trunc("day", UsageRecord.created_at), "YYYY-MM-DD")
    )
    by_model = await bucket(UsageRecord.model)
    by_agent = await bucket(
        func.coalesce(Agent.name, "(no agent)"), (Agent, Agent.id == UsageRecord.agent_id)
    )
    totals = (
        await session.execute(
            select(
                func.coalesce(func.sum(case((counted, UsageRecord.cost_usd), else_=0)), 0),
                func.count(UsageRecord.id),
                func.count(case((UsageRecord.status == UsageStatus.failed, 1))),
            ).where(*base)
        )
    ).one()
    return UsageSummary(
        days=days,
        by_day=by_day,
        by_model=by_model,
        by_agent=by_agent,
        total_cost_usd=totals[0],
        total_calls=totals[1],
        failed_calls=totals[2],
    )
