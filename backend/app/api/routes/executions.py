from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep
from app.models import Execution
from app.schemas.execution import ExecutionOut

router = APIRouter(prefix="/executions", tags=["executions"])


@router.get("", response_model=list[ExecutionOut])
async def list_executions(
    user: CurrentUser,
    session: SessionDep,
    agent_id: uuid.UUID | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[Execution]:
    stmt = select(Execution).where(Execution.user_id == user.id)
    if agent_id is not None:
        stmt = stmt.where(Execution.agent_id == agent_id)
    stmt = stmt.order_by(Execution.created_at.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars())


@router.get("/{execution_id}", response_model=ExecutionOut)
async def get_execution(
    execution_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> Execution:
    execution = await session.get(Execution, execution_id)
    if execution is None or execution.user_id != user.id:
        raise HTTPException(status_code=404, detail="Execution not found")
    return execution
