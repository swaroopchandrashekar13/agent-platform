"""Approval decisions: approve (optionally edited), reject, or request a revision.

A decision updates the waiting step and re-queues the run, which then continues on a fresh
graph thread. Finished steps are reused, so nothing completed is repeated.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ApprovalKind,
    ApprovalRequest,
    ApprovalStatus,
    RunStatus,
    StepStatus,
    WorkflowRun,
    WorkflowStepRun,
)
from app.orchestrator.definition import WorkflowDefinition
from app.orchestrator.engine import emit_handoffs
from app.orchestrator.events import add_event
from app.orchestrator.service import WorkflowError, requeue


async def _context(
    session: AsyncSession, approval: ApprovalRequest
) -> tuple[WorkflowRun | None, WorkflowStepRun | None]:
    if approval.status != ApprovalStatus.pending:
        raise WorkflowError(f"This request was already {approval.status.replace('_', ' ')}", 409)
    if approval.run_id is None:
        return None, None
    run = (
        await session.execute(
            select(WorkflowRun).where(WorkflowRun.id == approval.run_id).with_for_update()
        )
    ).scalar_one()
    row = (
        await session.execute(
            select(WorkflowStepRun).where(
                WorkflowStepRun.run_id == run.id, WorkflowStepRun.step_key == approval.step_key
            )
        )
    ).scalar_one()
    return run, row


def _decide(approval: ApprovalRequest, status: str, user_id: uuid.UUID, note: str | None) -> None:
    approval.status = status
    approval.decided_by = user_id
    approval.decided_at = datetime.now(UTC)
    approval.response_note = note


def _maybe_requeue(session: AsyncSession, run: WorkflowRun | None, message: str) -> None:
    if run is not None and run.status == RunStatus.awaiting_approval:
        requeue(session, run, message)


async def approve(
    session: AsyncSession,
    approval: ApprovalRequest,
    user_id: uuid.UUID,
    *,
    edited_payload: dict | None = None,
    note: str | None = None,
) -> ApprovalRequest:
    run, row = await _context(session, approval)
    if approval.kind == ApprovalKind.step_output:
        if edited_payload is not None:
            output = edited_payload.get("output")
            if not isinstance(output, str) or not output.strip():
                raise WorkflowError("An edited output must be non-empty text")
            approval.edited_payload = {"output": output}
        final = (approval.edited_payload or approval.payload).get("output", "")
        _decide(approval, ApprovalStatus.approved, user_id, note)
        approval.consumed_at = datetime.now(UTC)
        if run is not None and row is not None:
            definition = WorkflowDefinition.model_validate(run.definition)
            row.output = final
            row.status = StepStatus.succeeded
            row.error = None
            row.completed_at = datetime.now(UTC)
            row.verification = {
                **row.verification,
                "approved_by_user": True,
                "edited_by_user": edited_payload is not None,
            }
            if edited_payload is not None:
                row.is_demo_output = False  # the text is now the user's own
            emit_handoffs(session, definition, run.id, row.step_key, row.agent_id, final)
            add_event(
                session,
                run.id,
                "approval.approved",
                "You approved this step" + (" with edits." if edited_payload else "."),
                step_key=row.step_key,
                data={"approval_id": str(approval.id)},
            )
    else:  # tool call: the step runs again and the gate uses this approval once
        if edited_payload is not None:
            args = edited_payload.get("args")
            if not isinstance(args, dict):
                raise WorkflowError("Edited tool arguments must be an object under 'args'")
            approval.edited_payload = {"args": args}
        _decide(approval, ApprovalStatus.approved, user_id, note)
        if run is not None and row is not None:
            row.status = StepStatus.pending
            add_event(
                session,
                run.id,
                "approval.approved",
                f"You approved the call to {approval.tool_name}"
                + (" with edited arguments." if edited_payload else "."),
                step_key=row.step_key,
                data={"approval_id": str(approval.id)},
            )
    _maybe_requeue(session, run, "Continuing after your approval.")
    return approval


async def reject(
    session: AsyncSession, approval: ApprovalRequest, user_id: uuid.UUID, *, note: str | None
) -> ApprovalRequest:
    run, row = await _context(session, approval)
    _decide(approval, ApprovalStatus.rejected, user_id, note)
    if run is not None and row is not None:
        what = "output" if approval.kind == ApprovalKind.step_output else "tool call"
        row.status = StepStatus.failed
        row.error = f"Rejected by you{': ' + note if note else '.'}"
        row.completed_at = datetime.now(UTC)
        row.verification = {**row.verification, "rejected": True}
        add_event(
            session,
            run.id,
            "approval.rejected",
            f"You rejected this {what}; steps that depend on it will be skipped.",
            step_key=row.step_key,
            level="warning",
            data={"approval_id": str(approval.id)},
        )
    _maybe_requeue(session, run, "Continuing after your rejection; dependent steps are skipped.")
    return approval


async def request_revision(
    session: AsyncSession, approval: ApprovalRequest, user_id: uuid.UUID, *, feedback: str
) -> ApprovalRequest:
    if approval.kind != ApprovalKind.step_output:
        raise WorkflowError(
            "Tool calls can't be revised; edit the arguments and approve, or reject.", 409
        )
    run, row = await _context(session, approval)
    _decide(approval, ApprovalStatus.revision_requested, user_id, feedback)
    if run is not None and row is not None:
        row.verification = {
            **row.verification,
            "revision": {"feedback": feedback, "previous_output": approval.payload.get("output")},
        }
        row.status = StepStatus.pending
        row.output = None
        add_event(
            session,
            run.id,
            "approval.revision_requested",
            "You asked for changes; the agent will revise its answer.",
            step_key=row.step_key,
            data={"approval_id": str(approval.id)},
        )
    _maybe_requeue(session, run, "Re-running the step with your feedback.")
    return approval
