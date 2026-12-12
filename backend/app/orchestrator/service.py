"""Workflow operations shared by the API and the CLI: install, enqueue, cancel, resume."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.service import get_or_install_template_agent
from app.models import (
    Agent,
    RunStatus,
    StepStatus,
    Workflow,
    WorkflowRun,
    WorkflowStepRun,
)
from app.orchestrator.definition import WorkflowDefinition
from app.orchestrator.events import add_event
from app.orchestrator.templates import WORKFLOW_TEMPLATES


class WorkflowError(Exception):
    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


async def check_agents_owned(
    session: AsyncSession, user_id: uuid.UUID, definition: WorkflowDefinition
) -> None:
    ids = definition.agent_ids()
    owned = set(
        (
            await session.execute(
                select(Agent.id).where(Agent.owner_id == user_id, Agent.id.in_(ids))
            )
        ).scalars()
    )
    missing = ids - owned
    if missing:
        raise WorkflowError(f"Unknown agent id(s): {', '.join(sorted(map(str, missing)))}")


async def install_workflow_template(
    session: AsyncSession, user_id: uuid.UUID, key: str
) -> Workflow:
    tpl = WORKFLOW_TEMPLATES.get(key)
    if tpl is None:
        raise WorkflowError("Workflow template not found", 404)
    agents = {
        k: await get_or_install_template_agent(session, user_id, k) for k in tpl.agent_templates
    }
    definition = WorkflowDefinition.model_validate(
        {
            "final_output": tpl.final_output,
            "steps": [
                {
                    "key": s.key,
                    "title": s.title,
                    "agent_id": agents[s.agent_template].id,
                    "instructions": s.instructions,
                    "depends_on": list(s.depends_on),
                    "required_sections": list(s.required_sections),
                    "max_retries": s.max_retries,
                    "run_if": s.run_if,
                }
                for s in tpl.steps
            ],
        }
    )
    names = set(
        (await session.execute(select(Workflow.name).where(Workflow.owner_id == user_id))).scalars()
    )
    name, n = tpl.name, 2
    while name in names:
        name, n = f"{tpl.name} {n}", n + 1
    wf = Workflow(
        owner_id=user_id,
        name=name,
        description=tpl.description,
        definition=definition.model_dump(mode="json"),
        budget_limit_usd=tpl.budget_limit_usd,
        source=f"template:{tpl.key}",
    )
    session.add(wf)
    await session.flush()
    return wf


async def enqueue_run(
    session: AsyncSession,
    workflow: Workflow,
    *,
    objective: str,
    budget_limit_usd: Decimal | None = None,
    priority: int = 0,
) -> WorkflowRun:
    definition = WorkflowDefinition.model_validate(workflow.definition)
    await check_agents_owned(session, workflow.owner_id, definition)
    run = WorkflowRun(
        user_id=workflow.owner_id,
        workflow_id=workflow.id,
        objective=objective,
        definition=definition.model_dump(mode="json"),
        budget_limit_usd=budget_limit_usd
        if budget_limit_usd is not None
        else workflow.budget_limit_usd,
        status=RunStatus.queued,
        priority=priority,
    )
    session.add(run)
    await session.flush()
    for step in definition.steps:
        session.add(WorkflowStepRun(run_id=run.id, step_key=step.key, agent_id=step.agent_id))
    add_event(
        session,
        run.id,
        "run.queued",
        f"Queued '{workflow.name}' with {len(definition.steps)} steps "
        f"(budget ${run.budget_limit_usd}).",
    )
    return run


async def cancel_run(session: AsyncSession, run: WorkflowRun) -> WorkflowRun:
    if run.status == RunStatus.queued:
        run.status = RunStatus.cancelled
        run.completed_at = datetime.now(UTC)
        for row in (
            await session.execute(select(WorkflowStepRun).where(WorkflowStepRun.run_id == run.id))
        ).scalars():
            if row.status == StepStatus.pending:
                row.status = StepStatus.cancelled
        add_event(session, run.id, "run.cancelled", "Cancelled before it started.")
    elif run.status == RunStatus.running:
        run.cancel_requested = True
        add_event(
            session,
            run.id,
            "run.cancel_requested",
            "Stopping: running steps finish their current model call, the rest won't start.",
            level="warning",
        )
    else:
        raise WorkflowError(f"A {run.status} run can't be cancelled", 409)
    return run


async def resume_run(
    session: AsyncSession, run: WorkflowRun, *, budget_limit_usd: Decimal | None = None
) -> WorkflowRun:
    """Re-queue a failed, paused or cancelled run. Succeeded steps keep their output."""
    if run.status not in (RunStatus.failed, RunStatus.paused_budget, RunStatus.cancelled):
        raise WorkflowError(f"A {run.status} run can't be resumed", 409)
    reset = 0
    for row in (
        await session.execute(select(WorkflowStepRun).where(WorkflowStepRun.run_id == run.id))
    ).scalars():
        if row.status != StepStatus.succeeded:
            row.status = StepStatus.pending
            row.error = None
            row.completed_at = None
            reset += 1
    if budget_limit_usd is not None:
        run.budget_limit_usd = budget_limit_usd
    run.status = RunStatus.queued
    run.graph_epoch += 1
    run.claims = 0
    run.cancel_requested = False
    run.error = None
    run.completed_at = None
    run.worker_id = None
    run.lease_expires_at = None
    add_event(
        session,
        run.id,
        "run.requeued",
        f"Resumed by the user: {reset} step(s) will run again; completed steps are kept.",
    )
    return run
