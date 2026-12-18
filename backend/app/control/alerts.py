"""Budget alerts: notify once per threshold per period when spending crosses a limit share."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.control.notifications import notify
from app.models import BudgetPolicy, UserSettings


async def check_budget_alerts(
    session: AsyncSession, user_id: uuid.UUID, now: datetime | None = None
) -> list[str]:
    from app.gateway.budget import _period_starts, spend_since

    now = now or datetime.now(UTC)
    policy = await session.get(BudgetPolicy, user_id)
    if policy is None:
        return []
    settings = await session.get(UserSettings, user_id)
    thresholds = sorted(settings.alert_thresholds if settings else [50, 80, 100])
    day_start, month_start = _period_starts(now)
    raised = []
    for period, start, limit, key in (
        ("daily", day_start, policy.daily_limit_usd, now.strftime("%Y-%m-%d")),
        ("monthly", month_start, policy.monthly_limit_usd, now.strftime("%Y-%m")),
    ):
        if limit <= 0:
            continue
        spent = await spend_since(session, user_id, start)
        pct = spent / limit * Decimal(100)
        for t in thresholds:
            if pct < t:
                continue
            severity = "critical" if t >= 100 else "warning" if t >= 80 else "info"
            added = await notify(
                session,
                user_id,
                kind="budget_alert",
                severity=severity,
                title=f"{period.capitalize()} spending reached {t}% of your limit",
                body=f"${spent:.4f} of ${limit:.2f} spent "
                + ("today." if period == "daily" else "this month."),
                link="/costs",
                dedupe_key=f"budget:{period}:{key}:{t}",
                data={"period": period, "threshold": t, "spent_usd": str(spent)},
            )
            if added:
                raised.append(f"{period}:{t}")
    return raised
