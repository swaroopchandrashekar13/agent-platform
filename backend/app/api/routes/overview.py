from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text

from app.api.deps import CurrentUser, GatewayDep, SessionDep
from app.core import preflight
from app.core.config import get_settings
from app.core.db import get_engine
from app.gateway.budget import _period_starts, spend_since
from app.models import Agent, AgentStatus, Execution, ExecutionStatus, RunStatus, WorkflowRun

router = APIRouter(tags=["overview"])


@router.get("/overview")
async def overview(user: CurrentUser, session: SessionDep, gateway: GatewayDep) -> dict:
    agents_total, agents_active = (
        await session.execute(
            select(
                func.count(Agent.id),
                func.count(Agent.id).filter(Agent.status == AgentStatus.active),
            ).where(Agent.owner_id == user.id)
        )
    ).one()
    status_counts = dict(
        (
            await session.execute(
                select(Execution.status, func.count(Execution.id))
                .where(Execution.user_id == user.id)
                .group_by(Execution.status)
            )
        ).all()
    )
    run_counts = dict(
        (
            await session.execute(
                select(WorkflowRun.status, func.count(WorkflowRun.id))
                .where(WorkflowRun.user_id == user.id)
                .group_by(WorkflowRun.status)
            )
        ).all()
    )
    day_start, month_start = _period_starts(datetime.now(UTC))
    health = await gateway.provider_health()
    return {
        "agents_total": agents_total,
        "agents_active": agents_active,
        "executions": {s.value: int(status_counts.get(s, 0)) for s in ExecutionStatus},
        "workflow_runs": {s.value: int(run_counts.get(s.value, 0)) for s in RunStatus},
        "spend_today_usd": str(await spend_since(session, user.id, day_start)),
        "spend_month_usd": str(await spend_since(session, user.id, month_start)),
        "providers": health,
    }


@router.get("/health", tags=["health"])
async def health(session: SessionDep) -> dict:
    await session.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}


@router.get("/health/live", tags=["health"])
async def live() -> dict:
    """Liveness: the process is up and serving requests. Touches nothing else."""
    return {"status": "ok"}


@router.get("/health/ready", tags=["health"])
async def ready(request: Request) -> JSONResponse:
    """Readiness: the database answers, migrations are applied and storage is writable.

    Public, so it reports only check names and results. `python -m app.core.preflight` on the
    server prints the details.
    """
    checks = await preflight.check_database(get_engine())
    checks += await preflight.check_media(get_settings())
    worker = getattr(request.app.state, "worker_task", None)
    if worker is not None:
        checks.append(preflight.Check("worker", not worker.done()))
    result = preflight.summarize(checks)
    body = {
        "status": result["status"],
        "checks": {c["name"]: c["ok"] for c in result["checks"]},
    }
    return JSONResponse(body, status_code=200 if result["status"] == "ready" else 503)
