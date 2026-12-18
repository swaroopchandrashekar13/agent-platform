"""Emergency stop: halt every agent for one user, or (admin) for the whole deployment."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.control.settings import GLOBAL_HALT, get_or_create_settings
from app.models import (
    OPEN_RUN_STATUSES,
    ApprovalRequest,
    ApprovalStatus,
    SystemControl,
    WorkflowRun,
)
from app.orchestrator.service import cancel_run


async def _stop_runs(session: AsyncSession, user_id: uuid.UUID | None) -> dict[str, int]:
    stmt = select(WorkflowRun).where(WorkflowRun.status.in_(OPEN_RUN_STATUSES))
    if user_id is not None:
        stmt = stmt.where(WorkflowRun.user_id == user_id)
    counts = {"runs_cancelled": 0, "runs_stopping": 0}
    for run in (await session.execute(stmt.with_for_update())).scalars():
        was_running = run.status == "running"
        await cancel_run(session, run)
        counts["runs_stopping" if was_running else "runs_cancelled"] += 1
    approvals = select(ApprovalRequest).where(ApprovalRequest.status == ApprovalStatus.pending)
    if user_id is not None:
        approvals = approvals.where(ApprovalRequest.user_id == user_id)
    n = 0
    for approval in (await session.execute(approvals)).scalars():
        approval.status = ApprovalStatus.cancelled
        approval.response_note = "All agents were stopped."
        approval.decided_at = datetime.now(UTC)
        n += 1
    counts["approvals_cancelled"] = n
    return counts


async def stop_all(session: AsyncSession, user_id: uuid.UUID, reason: str | None) -> dict:
    settings = await get_or_create_settings(session, user_id)
    settings.agents_halted = True
    settings.halted_at = datetime.now(UTC)
    settings.halt_reason = reason
    return await _stop_runs(session, user_id)


async def resume_agents(session: AsyncSession, user_id: uuid.UUID) -> None:
    settings = await get_or_create_settings(session, user_id)
    settings.agents_halted = False
    settings.halted_at = None
    settings.halt_reason = None


async def set_global_halt(
    session: AsyncSession, admin_id: uuid.UUID, on: bool, reason: str | None
) -> dict:
    row = await session.get(SystemControl, GLOBAL_HALT)
    value = {"on": on, "reason": reason, "at": datetime.now(UTC).isoformat()}
    if row is None:
        session.add(SystemControl(key=GLOBAL_HALT, value=value, updated_by=admin_id))
    else:
        row.value = value
        row.updated_by = admin_id
    return await _stop_runs(session, None) if on else {}
