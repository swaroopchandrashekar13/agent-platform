"""Cost tracking and forecasting across days, models, providers, agents and workflows."""

from __future__ import annotations

import calendar
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Query
from sqlalchemy import case, func, select

from app.api.deps import CurrentUser, SessionDep
from app.gateway.budget import _period_starts, get_or_create_policy, spend_since
from app.models import Agent, UsageRecord, UsageStatus, Workflow, WorkflowRun
from app.schemas.control import AgentBudgetUse, CostBucket, CostForecast, CostOverview

router = APIRouter(tags=["costs"])

CENT = Decimal("0.000001")


def forecast(
    *,
    now: datetime,
    today: Decimal,
    month: Decimal,
    last7: Decimal,
    daily_limit: Decimal,
    monthly_limit: Decimal,
) -> CostForecast:
    """Project month-end spend from the last 7 days' average (or month-to-date if newer)."""
    day_start, month_start = _period_starts(now)
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    elapsed = max((now - month_start).total_seconds() / 86400, 1 / 24)
    window = min(7.0, elapsed)
    avg_daily = (last7 / Decimal(str(window))).quantize(CENT)
    remaining_days = Decimal(str(max(days_in_month - elapsed, 0)))
    projected = (month + avg_daily * remaining_days).quantize(CENT)
    days_until = None
    if avg_daily > 0 and monthly_limit > month:
        days_until = round(float((monthly_limit - month) / avg_daily), 1)
    if month == 0 and last7 == 0:
        status, note = (
            "no_spend",
            "No paid usage yet: everything so far ran on free or local models.",
        )
    elif month >= monthly_limit or today >= daily_limit:
        status, note = "over_limit", "A spending limit is reached; paid calls are paused."
    elif projected > monthly_limit:
        status = "at_risk"
        note = (
            f"At the last 7 days' pace you'd reach ${projected:.2f} this month, above your "
            f"${monthly_limit:.2f} limit. Calls stop at the limit."
        )
    else:
        status = "on_track"
        note = f"Projected ${projected:.2f} of your ${monthly_limit:.2f} monthly limit."
    return CostForecast(
        spent_today_usd=today,
        spent_this_month_usd=month,
        daily_limit_usd=daily_limit,
        monthly_limit_usd=monthly_limit,
        avg_daily_last_7_usd=avg_daily,
        projected_month_usd=projected,
        status=status,
        days_until_monthly_limit=days_until,
        note=note,
    )


@router.get("/costs/overview", response_model=CostOverview)
async def cost_overview(
    user: CurrentUser, session: SessionDep, days: int = Query(default=30, ge=1, le=365)
) -> CostOverview:
    now = datetime.now(UTC)
    # The last `days` calendar days (UTC), today included.
    since = datetime.combine(now.date() - timedelta(days=days - 1), datetime.min.time(), UTC)
    counted = UsageRecord.status != UsageStatus.failed
    base = (UsageRecord.user_id == user.id, UsageRecord.created_at >= since)

    async def buckets(key_expr, label_expr=None, join=None) -> list[CostBucket]:
        cols = [key_expr.label("key")]
        if label_expr is not None:
            cols.append(label_expr.label("label"))
        stmt = select(
            *cols,
            func.count(UsageRecord.id),
            func.coalesce(func.sum(UsageRecord.prompt_tokens), 0),
            func.coalesce(func.sum(UsageRecord.completion_tokens), 0),
            func.coalesce(func.sum(UsageRecord.cost_usd), 0),
        ).where(*base, counted)
        for target, on in join or []:
            stmt = stmt.outerjoin(target, on)
        group = [key_expr] + ([label_expr] if label_expr is not None else [])
        stmt = stmt.group_by(*group).order_by(func.sum(UsageRecord.cost_usd).desc(), key_expr)
        out = []
        for row in (await session.execute(stmt)).all():
            key, rest = row[0], row[1:]
            label = None
            if label_expr is not None:
                label, rest = rest[0], rest[1:]
            calls, pt, ct, cost = rest
            out.append(
                CostBucket(
                    key=str(key) if key is not None else "none",
                    label=label,
                    calls=calls,
                    prompt_tokens=pt,
                    completion_tokens=ct,
                    cost_usd=cost,
                )
            )
        return out

    day_expr = func.to_char(func.date_trunc("day", UsageRecord.created_at), "YYYY-MM-DD")
    by_day_map = {b.key: b for b in await buckets(day_expr)}
    by_day = []
    start: date = since.date()
    for i in range(days):
        d = (start + timedelta(days=i)).isoformat()
        by_day.append(
            by_day_map.get(
                d,
                CostBucket(
                    key=d, calls=0, prompt_tokens=0, completion_tokens=0, cost_usd=Decimal(0)
                ),
            )
        )

    by_model = await buckets(UsageRecord.model)
    by_provider = await buckets(UsageRecord.provider)
    by_agent = await buckets(
        UsageRecord.agent_id, Agent.name, [(Agent, Agent.id == UsageRecord.agent_id)]
    )
    by_workflow = await buckets(
        WorkflowRun.workflow_id,
        Workflow.name,
        [
            (WorkflowRun, WorkflowRun.id == UsageRecord.workflow_run_id),
            (Workflow, Workflow.id == WorkflowRun.workflow_id),
        ],
    )
    by_workflow = [b for b in by_workflow if b.key != "none"]

    totals = (
        await session.execute(
            select(
                func.coalesce(func.sum(case((counted, UsageRecord.cost_usd), else_=0)), 0),
                func.count(UsageRecord.id),
                func.count(UsageRecord.id).filter(UsageRecord.status == UsageStatus.failed),
                func.count(UsageRecord.id).filter(counted, UsageRecord.provider == "demo"),
                func.count(UsageRecord.id).filter(counted, UsageRecord.estimated_cost_usd == 0),
                func.count(UsageRecord.id).filter(counted, UsageRecord.estimated_cost_usd > 0),
                func.coalesce(func.sum(UsageRecord.prompt_tokens).filter(counted), 0),
                func.coalesce(func.sum(UsageRecord.completion_tokens).filter(counted), 0),
            ).where(*base)
        )
    ).one()

    policy = await get_or_create_policy(session, user.id)
    day_start, month_start = _period_starts(now)
    today = await spend_since(session, user.id, day_start)
    month = await spend_since(session, user.id, month_start)
    last7 = await spend_since(session, user.id, max(now - timedelta(days=7), month_start))

    agent_rows = (
        await session.execute(
            select(Agent.id, Agent.name, Agent.budget_limit_usd).where(Agent.owner_id == user.id)
        )
    ).all()
    agent_budgets = []
    for agent_id, name, limit in agent_rows:
        spent = await spend_since(session, user.id, month_start, agent_id=agent_id)
        agent_budgets.append(
            AgentBudgetUse(
                agent_id=agent_id,
                name=name,
                spent_this_month_usd=spent,
                limit_usd=limit,
                used_pct=round(float(spent / limit * 100), 1) if limit > 0 else 0.0,
            )
        )
    agent_budgets.sort(key=lambda a: a.used_pct, reverse=True)
    await session.commit()

    return CostOverview(
        days=days,
        total_cost_usd=totals[0],
        total_calls=totals[1],
        failed_calls=totals[2],
        demo_calls=totals[3],
        free_calls=totals[4],
        paid_calls=totals[5],
        prompt_tokens=totals[6],
        completion_tokens=totals[7],
        forecast=forecast(
            now=now,
            today=today,
            month=month,
            last7=last7,
            daily_limit=policy.daily_limit_usd,
            monthly_limit=policy.monthly_limit_usd,
        ),
        by_day=by_day,
        by_model=by_model,
        by_provider=by_provider,
        by_agent=by_agent,
        by_workflow=by_workflow,
        agent_budgets=agent_budgets,
    )
