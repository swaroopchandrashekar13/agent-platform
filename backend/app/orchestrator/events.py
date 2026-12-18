"""Execution log and agent-to-agent message helpers."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models import AgentMessage, WorkflowEvent

log = get_logger("traceforge.workflow")

# Hand-offs carry a dependency's full output up to this size; longer outputs are cut with a note.
MAX_HANDOFF_CHARS = 12000


def add_event(
    session: AsyncSession,
    run_id: uuid.UUID,
    event: str,
    message: str = "",
    *,
    step_key: str | None = None,
    level: str = "info",
    data: dict | None = None,
) -> WorkflowEvent:
    """Append to the run's execution log (caller commits) and mirror it to structured logs."""
    row = WorkflowEvent(
        run_id=run_id,
        step_key=step_key,
        level=level,
        event=event,
        message=message[:4000],
        data=data or {},
    )
    session.add(row)
    getattr(log, "warning" if level == "warning" else "error" if level == "error" else "info")(
        event, run_id=str(run_id), step=step_key, detail=message[:500]
    )
    return row


def add_message(
    session: AsyncSession,
    run_id: uuid.UUID,
    *,
    kind: str,
    content: str,
    from_step: str | None = None,
    from_agent_id: uuid.UUID | None = None,
    to_step: str | None = None,
) -> AgentMessage:
    if len(content) > MAX_HANDOFF_CHARS:
        content = content[:MAX_HANDOFF_CHARS] + "\n\n[... cut by TraceForge: output too long]"
    row = AgentMessage(
        run_id=run_id,
        kind=kind,
        content=content,
        from_step=from_step,
        from_agent_id=from_agent_id,
        to_step=to_step,
    )
    session.add(row)
    return row
