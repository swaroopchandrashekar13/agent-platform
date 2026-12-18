"""Budget guard: hard spending limits enforced before every model call.

Flow per call: `reserve()` (estimate held against every applicable limit, under a row lock on
the user's budget policy so concurrent calls cannot overspend) -> provider call ->
`settle()` with actual tokens, or `release()` if the call failed.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.control.alerts import check_budget_alerts
from app.gateway.registry import ModelSpec
from app.models import Agent, BudgetPolicy, UsageRecord, UsageStatus, WorkflowRun


class BudgetDenied(Exception):
    def __init__(self, reason: str, code: str) -> None:
        super().__init__(reason)
        self.reason = reason
        self.code = code


@dataclass
class Reservation:
    usage_id: uuid.UUID
    estimated_cost: Decimal


def _period_starts(now: datetime) -> tuple[datetime, datetime]:
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month = day.replace(day=1)
    return day, month


async def get_or_create_policy(session: AsyncSession, user_id: uuid.UUID) -> BudgetPolicy:
    policy = await session.get(BudgetPolicy, user_id)
    if policy is None:
        policy = BudgetPolicy(user_id=user_id)
        session.add(policy)
        await session.flush()
    return policy


async def spend_since(
    session: AsyncSession, user_id: uuid.UUID, since: datetime, **filters
) -> Decimal:
    stmt = select(func.coalesce(func.sum(UsageRecord.cost_usd), 0)).where(
        UsageRecord.user_id == user_id,
        UsageRecord.created_at >= since,
        UsageRecord.status.in_([UsageStatus.reserved, UsageStatus.settled]),
    )
    for column, value in filters.items():
        stmt = stmt.where(getattr(UsageRecord, column) == value)
    return Decimal((await session.execute(stmt)).scalar_one())


class BudgetGuard:
    def __init__(
        self, sessionmaker: async_sessionmaker[AsyncSession], *, paid_globally_enabled: bool
    ):
        self._sessionmaker = sessionmaker
        self.sessionmaker = sessionmaker
        self._paid_globally_enabled = paid_globally_enabled

    async def reserve(
        self,
        *,
        user_id: uuid.UUID,
        spec: ModelSpec,
        estimated_prompt_tokens: int,
        max_output_tokens: int,
        agent_id: uuid.UUID | None,
        execution_id: uuid.UUID | None,
        workflow_run_id: uuid.UUID | None = None,
        now: datetime | None = None,
    ) -> Reservation:
        now = now or datetime.now(UTC)
        estimate = spec.cost(estimated_prompt_tokens, max_output_tokens)
        async with self._sessionmaker() as session, session.begin():
            await get_or_create_policy(session, user_id)
            # Serialise reservations per user.
            policy = (
                await session.execute(
                    select(BudgetPolicy).where(BudgetPolicy.user_id == user_id).with_for_update()
                )
            ).scalar_one()

            if spec.is_paid:
                if not self._paid_globally_enabled:
                    raise BudgetDenied(
                        "Paid model calls are disabled for this deployment "
                        "(TRACEFORGE_PAID_CALLS_ENABLED=false).",
                        "paid_disabled_global",
                    )
                if not policy.paid_calls_enabled:
                    raise BudgetDenied(
                        "Paid model calls are disabled in your budget settings.",
                        "paid_disabled_user",
                    )

            if estimate > 0:
                day_start, month_start = _period_starts(now)
                checks: list[tuple[str, str, Decimal, Decimal]] = [
                    (
                        "daily",
                        "daily_limit",
                        await spend_since(session, user_id, day_start),
                        policy.daily_limit_usd,
                    ),
                    (
                        "monthly",
                        "monthly_limit",
                        await spend_since(session, user_id, month_start),
                        policy.monthly_limit_usd,
                    ),
                ]
                if spec.provider in policy.provider_monthly_limits:
                    checks.append(
                        (
                            f"provider '{spec.provider}' monthly",
                            "provider_limit",
                            await spend_since(
                                session, user_id, month_start, provider=spec.provider
                            ),
                            Decimal(str(policy.provider_monthly_limits[spec.provider])),
                        )
                    )
                if spec.id in policy.model_monthly_limits:
                    checks.append(
                        (
                            f"model '{spec.id}' monthly",
                            "model_limit",
                            await spend_since(session, user_id, month_start, model=spec.id),
                            Decimal(str(policy.model_monthly_limits[spec.id])),
                        )
                    )
                if agent_id is not None:
                    agent = await session.get(Agent, agent_id)
                    if agent is not None:
                        checks.append(
                            (
                                "agent monthly",
                                "agent_limit",
                                await spend_since(session, user_id, month_start, agent_id=agent_id),
                                agent.budget_limit_usd,
                            )
                        )
                if workflow_run_id is not None:
                    run = await session.get(WorkflowRun, workflow_run_id)
                    if run is not None:
                        checks.append(
                            (
                                "workflow run",
                                "workflow_limit",
                                await spend_since(
                                    session,
                                    user_id,
                                    run.created_at,
                                    workflow_run_id=workflow_run_id,
                                ),
                                run.budget_limit_usd,
                            )
                        )
                for label, code, spent, limit in checks:
                    if spent + estimate > limit:
                        raise BudgetDenied(
                            f"{label.capitalize()} budget would be exceeded: spent ${spent:.4f} "
                            f"+ estimated ${estimate:.4f} > limit ${limit:.4f}.",
                            code,
                        )

            record = UsageRecord(
                user_id=user_id,
                agent_id=agent_id,
                execution_id=execution_id,
                workflow_run_id=workflow_run_id,
                provider=spec.provider,
                model=spec.id,
                status=UsageStatus.reserved,
                prompt_tokens=estimated_prompt_tokens,
                completion_tokens=max_output_tokens,
                estimated_cost_usd=estimate,
                cost_usd=estimate,
            )
            session.add(record)
            await session.flush()
            return Reservation(usage_id=record.id, estimated_cost=estimate)

    async def settle(
        self,
        reservation: Reservation,
        *,
        spec: ModelSpec,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: int,
        error: str | None = None,
    ) -> Decimal:
        cost = spec.cost(prompt_tokens, completion_tokens)
        async with self._sessionmaker() as session, session.begin():
            record = await session.get(UsageRecord, reservation.usage_id)
            if record is None:
                raise RuntimeError("record is missing")
            record.status = UsageStatus.settled
            record.prompt_tokens = prompt_tokens
            record.completion_tokens = completion_tokens
            record.cost_usd = cost
            record.latency_ms = latency_ms
            record.error = error
            if cost > 0:
                await check_budget_alerts(session, record.user_id)
        return cost

    async def release(self, reservation: Reservation, *, latency_ms: int, error: str) -> None:
        async with self._sessionmaker() as session, session.begin():
            record = await session.get(UsageRecord, reservation.usage_id)
            if record is None:
                raise RuntimeError("record is missing")
            record.status = UsageStatus.failed
            record.cost_usd = Decimal("0")
            record.prompt_tokens = 0
            record.completion_tokens = 0
            record.latency_ms = latency_ms
            record.error = error[:2000]
