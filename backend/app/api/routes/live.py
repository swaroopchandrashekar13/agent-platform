"""Live execution monitoring over a WebSocket.

Protocol (JSON messages):
  client -> {"type": "auth", "token": "<access token>"}          first message, within 10 s
  client -> {"type": "subscribe", "run_id": "<uuid>" | null}      optional filter, any time
  server -> {"type": "ready", "cursor": <event id>}
  server -> {"type": "events", "events": [...]}                    new execution-log events
  server -> {"type": "runs", "runs": [...]}                        open and recently ended runs
  server -> {"type": "counts", "pending_approvals": n, "unread_notifications": n}
  server -> {"type": "ping"}                                       every 15 s when idle

The token is sent in a message rather than the URL so it never lands in access logs. The
server re-checks the token's expiry and closes with code 4401 when it lapses; the client
refreshes and reconnects. Events come from the database, so this works across processes and
workers without a message broker.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import func, or_, select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.security import decode_access_token
from app.models import (
    OPEN_RUN_STATUSES,
    ApprovalRequest,
    ApprovalStatus,
    Notification,
    User,
    Workflow,
    WorkflowEvent,
    WorkflowRun,
)

router = APIRouter()

BACKLOG = 50  # events sent on connect so the page isn't empty
BATCH = 200


def _event(e: WorkflowEvent, workflow: str | None) -> dict:
    return {
        "id": e.id,
        "run_id": str(e.run_id),
        "workflow": workflow,
        "step_key": e.step_key,
        "level": e.level,
        "event": e.event,
        "message": e.message,
        "data": e.data,
        "created_at": e.created_at.isoformat(),
    }


async def _authenticate(ws: WebSocket) -> tuple[uuid.UUID, float] | None:
    try:
        msg = await asyncio.wait_for(ws.receive_json(), timeout=10)
        payload = (
            decode_access_token(str(msg.get("token", ""))) if msg.get("type") == "auth" else None
        )
    except (TimeoutError, jwt.PyJWTError, ValueError, KeyError, WebSocketDisconnect):
        payload = None
    if payload is None:
        return None
    user_id = uuid.UUID(payload["sub"])
    async with get_sessionmaker()() as session:
        user = await session.get(User, user_id)
        if user is None or not user.is_active:
            return None
    return user_id, float(payload["exp"])


@router.websocket("/live")
async def live(ws: WebSocket) -> None:
    await ws.accept()
    auth = await _authenticate(ws)
    if auth is None:
        await ws.close(code=4401, reason="Not authenticated")
        return
    user_id, expires = auth
    state: dict = {"run_id": None}

    async def receive() -> None:
        while True:
            msg = await ws.receive_json()
            if msg.get("type") == "subscribe":
                try:
                    state["run_id"] = uuid.UUID(msg["run_id"]) if msg.get("run_id") else None
                except (ValueError, TypeError):
                    state["run_id"] = None
                state["resend"] = True

    reader = asyncio.create_task(receive())
    try:
        await _stream(ws, user_id, expires, state, reader)
    except WebSocketDisconnect:
        pass
    finally:
        reader.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await reader


async def _stream(ws: WebSocket, user_id: uuid.UUID, expires: float, state: dict, reader) -> None:
    poll = get_settings().live_poll_seconds
    sessionmaker = get_sessionmaker()
    cursor: int | None = None
    last_runs = None
    last_counts = None
    last_sent = time.monotonic()

    while True:
        if reader.done():
            return  # client went away
        if time.time() >= expires:
            await ws.close(code=4401, reason="Token expired")
            return
        async with sessionmaker() as session:
            run_filter = [WorkflowRun.user_id == user_id]
            if state.get("run_id"):
                run_filter.append(WorkflowRun.id == state["run_id"])
            if cursor is None or state.pop("resend", False):
                backlog = list(
                    (
                        await session.execute(
                            select(WorkflowEvent, Workflow.name)
                            .join(WorkflowRun, WorkflowRun.id == WorkflowEvent.run_id)
                            .outerjoin(Workflow, Workflow.id == WorkflowRun.workflow_id)
                            .where(*run_filter)
                            .order_by(WorkflowEvent.id.desc())
                            .limit(BACKLOG)
                        )
                    ).all()
                )
                backlog.reverse()
                newest = (
                    await session.execute(select(func.coalesce(func.max(WorkflowEvent.id), 0)))
                ).scalar_one()
                cursor = newest
                await ws.send_json({"type": "ready", "cursor": cursor})
                if backlog:
                    await ws.send_json(
                        {"type": "events", "events": [_event(e, n) for e, n in backlog]}
                    )
            else:
                rows = (
                    await session.execute(
                        select(WorkflowEvent, Workflow.name)
                        .join(WorkflowRun, WorkflowRun.id == WorkflowEvent.run_id)
                        .outerjoin(Workflow, Workflow.id == WorkflowRun.workflow_id)
                        .where(*run_filter, WorkflowEvent.id > cursor)
                        .order_by(WorkflowEvent.id)
                        .limit(BATCH)
                    )
                ).all()
                if rows:
                    cursor = rows[-1][0].id
                    await ws.send_json(
                        {"type": "events", "events": [_event(e, n) for e, n in rows]}
                    )
                    last_sent = time.monotonic()

            recent = datetime.now(UTC) - timedelta(minutes=15)
            runs = [
                {
                    "id": str(r.id),
                    "workflow": name,
                    "status": r.status,
                    "objective": r.objective[:200],
                    "cost_usd": str(r.cost_usd),
                    "started_at": r.started_at.isoformat() if r.started_at else None,
                    "worker_id": r.worker_id,
                }
                for r, name in (
                    await session.execute(
                        select(WorkflowRun, Workflow.name)
                        .outerjoin(Workflow, Workflow.id == WorkflowRun.workflow_id)
                        .where(
                            WorkflowRun.user_id == user_id,
                            or_(
                                WorkflowRun.status.in_(OPEN_RUN_STATUSES),
                                WorkflowRun.updated_at >= recent,
                            ),
                        )
                        .order_by(WorkflowRun.created_at.desc())
                        .limit(50)
                    )
                ).all()
            ]
            if runs != last_runs:
                await ws.send_json({"type": "runs", "runs": runs})
                last_runs = runs
                last_sent = time.monotonic()

            counts = {
                "pending_approvals": (
                    await session.execute(
                        select(func.count(ApprovalRequest.id)).where(
                            ApprovalRequest.user_id == user_id,
                            ApprovalRequest.status == ApprovalStatus.pending,
                        )
                    )
                ).scalar_one(),
                "unread_notifications": (
                    await session.execute(
                        select(func.count(Notification.id)).where(
                            Notification.user_id == user_id, Notification.read_at.is_(None)
                        )
                    )
                ).scalar_one(),
            }
            if counts != last_counts:
                await ws.send_json({"type": "counts", **counts})
                last_counts = counts
                last_sent = time.monotonic()

        if time.monotonic() - last_sent > 15:
            await ws.send_json({"type": "ping"})
            last_sent = time.monotonic()
        await asyncio.sleep(poll)
