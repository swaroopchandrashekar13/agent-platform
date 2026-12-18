"""Workflows, runs, the orchestrator and the agent registry."""

from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, GatewayDep, SessionDep
from app.gateway.budget import get_or_create_policy
from app.models import (
    OPEN_RUN_STATUSES,
    AgentMessage,
    Execution,
    UsageRecord,
    UsageStatus,
    Workflow,
    WorkflowEvent,
    WorkflowRun,
    WorkflowStepRun,
)
from app.orchestrator.planner import Planner, PlanningError
from app.orchestrator.registry import active_agents, capability_card
from app.orchestrator.service import (
    WorkflowError,
    cancel_run,
    check_agents_owned,
    enqueue_run,
    install_workflow_template,
    pause_run,
    resume_run,
)
from app.orchestrator.templates import WORKFLOW_TEMPLATES
from app.schemas.execution import ExecutionOut
from app.schemas.workflow import (
    EventOut,
    MessageOut,
    OrchestrateOut,
    OrchestrateRequest,
    PlanOut,
    PlanRequest,
    RunCreate,
    RunDetailOut,
    RunOut,
    RunResume,
    StepRunOut,
    WorkflowCreate,
    WorkflowOut,
    WorkflowTemplateOut,
    WorkflowUpdate,
)
from app.security.audit import audit

router = APIRouter(tags=["workflows"])


def _http(exc: WorkflowError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


async def _owned_workflow(session, user, workflow_id: uuid.UUID) -> Workflow:
    wf = await session.get(Workflow, workflow_id)
    if wf is None or wf.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return wf


async def _owned_run(session, user, run_id: uuid.UUID) -> WorkflowRun:
    run = await session.get(WorkflowRun, run_id)
    if run is None or run.user_id != user.id:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    return run


async def _commit_unique(session) -> None:
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=409, detail="You already have a workflow with that name"
        ) from None


# ---------- registry ----------


@router.get("/registry/agents")
async def registry(user: CurrentUser, session: SessionDep) -> list[dict]:
    """Active agents the orchestrator can assign work to."""
    return [capability_card(a) for a in await active_agents(session, user.id)]


# ---------- workflow templates ----------


@router.get("/workflow-templates", response_model=list[WorkflowTemplateOut])
async def list_workflow_templates(_: CurrentUser) -> list[WorkflowTemplateOut]:
    return [
        WorkflowTemplateOut(
            key=t.key,
            name=t.name,
            description=t.description,
            step_count=len(t.steps),
            agent_templates=t.agent_templates,
            example_objective=t.example_objective,
        )
        for t in WORKFLOW_TEMPLATES.values()
        if not t.extra.get("hidden")
    ]


@router.post("/workflow-templates/{key}/install", response_model=WorkflowOut, status_code=201)
async def install_template(key: str, user: CurrentUser, session: SessionDep) -> Workflow:
    try:
        wf = await install_workflow_template(session, user.id, key)
    except WorkflowError as exc:
        raise _http(exc) from None
    await _commit_unique(session)
    await session.refresh(wf)
    return wf


# ---------- workflows ----------


@router.get("/workflows", response_model=list[WorkflowOut])
async def list_workflows(user: CurrentUser, session: SessionDep) -> list[Workflow]:
    rows = await session.execute(
        select(Workflow).where(Workflow.owner_id == user.id).order_by(Workflow.created_at.desc())
    )
    return list(rows.scalars())


@router.post("/workflows", response_model=WorkflowOut, status_code=status.HTTP_201_CREATED)
async def create_workflow(body: WorkflowCreate, user: CurrentUser, session: SessionDep) -> Workflow:
    try:
        await check_agents_owned(session, user.id, body.definition)
    except WorkflowError as exc:
        raise _http(exc) from None
    wf = Workflow(
        owner_id=user.id,
        name=body.name,
        description=body.description,
        definition=body.definition.model_dump(mode="json"),
        budget_limit_usd=body.budget_limit_usd,
    )
    session.add(wf)
    await _commit_unique(session)
    await session.refresh(wf)
    return wf


@router.get("/workflows/{workflow_id}", response_model=WorkflowOut)
async def get_workflow(workflow_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Workflow:
    return await _owned_workflow(session, user, workflow_id)


@router.patch("/workflows/{workflow_id}", response_model=WorkflowOut)
async def update_workflow(
    workflow_id: uuid.UUID, body: WorkflowUpdate, user: CurrentUser, session: SessionDep
) -> Workflow:
    wf = await _owned_workflow(session, user, workflow_id)
    changes = body.model_dump(exclude_unset=True)
    if body.definition is not None:
        try:
            await check_agents_owned(session, user.id, body.definition)
        except WorkflowError as exc:
            raise _http(exc) from None
        changes["definition"] = body.definition.model_dump(mode="json")
    for field, value in changes.items():
        setattr(wf, field, value)
    await _commit_unique(session)
    await session.refresh(wf)
    return wf


@router.delete("/workflows/{workflow_id}", status_code=204)
async def delete_workflow(workflow_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> None:
    wf = await _owned_workflow(session, user, workflow_id)
    active = (
        await session.execute(
            select(func.count(WorkflowRun.id)).where(
                WorkflowRun.workflow_id == wf.id,
                WorkflowRun.status.in_(OPEN_RUN_STATUSES),
            )
        )
    ).scalar_one()
    if active:
        raise HTTPException(status_code=409, detail="Cancel this workflow's active runs first")
    await session.delete(wf)
    await session.commit()


@router.post("/workflows/{workflow_id}/runs", response_model=RunOut, status_code=202)
async def start_run(
    workflow_id: uuid.UUID, body: RunCreate, user: CurrentUser, session: SessionDep
) -> WorkflowRun:
    wf = await _owned_workflow(session, user, workflow_id)
    try:
        run = await enqueue_run(
            session, wf, objective=body.objective, budget_limit_usd=body.budget_limit_usd
        )
    except WorkflowError as exc:
        raise _http(exc) from None
    await session.commit()
    await session.refresh(run)
    return run


# ---------- orchestrator ----------


async def _plan(session, user, gateway, objective: str):
    agents = await active_agents(session, user.id)
    policy = await get_or_create_policy(session, user.id)
    await session.commit()
    try:
        return await Planner(gateway).plan(
            user_id=user.id,
            objective=objective,
            agents=agents,
            max_tokens=min(policy.max_tokens_per_request, 2000),
        )
    except PlanningError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.post("/orchestrator/plan", response_model=PlanOut)
async def plan(
    body: PlanRequest, user: CurrentUser, session: SessionDep, gateway: GatewayDep
) -> PlanOut:
    """Preview the plan the orchestrator would make. Nothing is saved or run."""
    result = await _plan(session, user, gateway, body.objective)
    return PlanOut(
        name=result.name, definition=result.definition, source=result.source, notes=result.notes
    )


@router.post("/orchestrator/run", response_model=OrchestrateOut, status_code=202)
async def orchestrate(
    body: OrchestrateRequest, user: CurrentUser, session: SessionDep, gateway: GatewayDep
) -> OrchestrateOut:
    """Plan a workflow for a natural-language objective, save it and queue a run."""
    result = await _plan(session, user, gateway, body.objective)
    names = set(
        (await session.execute(select(Workflow.name).where(Workflow.owner_id == user.id))).scalars()
    )
    name, n = result.name, 2
    while name in names:
        name, n = f"{result.name} ({n})", n + 1
    wf = Workflow(
        owner_id=user.id,
        name=name[:160],
        description="Planned by the orchestrator. " + " ".join(result.notes),
        definition=result.definition.model_dump(mode="json"),
        budget_limit_usd=body.budget_limit_usd or Decimal("0.50"),
        source=result.source,
        objective=body.objective,
    )
    session.add(wf)
    await session.flush()
    run = await enqueue_run(session, wf, objective=body.objective)
    await session.commit()
    await session.refresh(wf)
    await session.refresh(run)
    return OrchestrateOut(
        workflow=WorkflowOut.model_validate(wf),
        run=RunOut.model_validate(run),
        plan_source=result.source,
        plan_notes=result.notes,
    )


# ---------- runs ----------


@router.get("/workflow-runs", response_model=list[RunOut])
async def list_runs(
    user: CurrentUser,
    session: SessionDep,
    workflow_id: uuid.UUID | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[WorkflowRun]:
    stmt = select(WorkflowRun).where(WorkflowRun.user_id == user.id)
    if workflow_id is not None:
        stmt = stmt.where(WorkflowRun.workflow_id == workflow_id)
    if status_filter:
        stmt = stmt.where(WorkflowRun.status == status_filter)
    stmt = stmt.order_by(WorkflowRun.created_at.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars())


@router.get("/workflow-runs/{run_id}", response_model=RunDetailOut)
async def get_run(run_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> RunDetailOut:
    run = await _owned_run(session, user, run_id)
    wf = await session.get(Workflow, run.workflow_id)
    order = {s["key"]: i for i, s in enumerate(run.definition["steps"])}
    steps = sorted(
        (
            await session.execute(select(WorkflowStepRun).where(WorkflowStepRun.run_id == run.id))
        ).scalars(),
        key=lambda r: order.get(r.step_key, 999),
    )
    spent = (
        await session.execute(
            select(func.coalesce(func.sum(UsageRecord.cost_usd), 0)).where(
                UsageRecord.workflow_run_id == run.id,
                UsageRecord.status.in_([UsageStatus.reserved, UsageStatus.settled]),
            )
        )
    ).scalar_one()
    return RunDetailOut(
        **RunOut.model_validate(run).model_dump(),
        workflow_name=wf.name if wf else "(deleted)",
        definition=run.definition,
        steps=[StepRunOut.model_validate(s) for s in steps],
        spent_so_far_usd=Decimal(spent),
    )


@router.get("/workflow-runs/{run_id}/events", response_model=list[EventOut])
async def run_events(
    run_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    after: int = Query(default=0, ge=0, description="Return events with id greater than this"),
    limit: int = Query(default=500, ge=1, le=2000),
) -> list[WorkflowEvent]:
    await _owned_run(session, user, run_id)
    stmt = (
        select(WorkflowEvent)
        .where(WorkflowEvent.run_id == run_id, WorkflowEvent.id > after)
        .order_by(WorkflowEvent.id)
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars())


@router.get("/workflow-runs/{run_id}/messages", response_model=list[MessageOut])
async def run_messages(
    run_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> list[AgentMessage]:
    await _owned_run(session, user, run_id)
    stmt = (
        select(AgentMessage).where(AgentMessage.run_id == run_id).order_by(AgentMessage.created_at)
    )
    return list((await session.execute(stmt)).scalars())


@router.get("/workflow-runs/{run_id}/executions", response_model=list[ExecutionOut])
async def run_executions(
    run_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> list[Execution]:
    await _owned_run(session, user, run_id)
    stmt = (
        select(Execution).where(Execution.workflow_run_id == run_id).order_by(Execution.created_at)
    )
    return list((await session.execute(stmt)).scalars())


async def _run_action(session, request, user, run_id, action: str, fn) -> WorkflowRun:
    run = await _owned_run(session, user, run_id)
    try:
        await fn(run)
    except WorkflowError as exc:
        raise _http(exc) from None
    audit(
        session,
        action=f"run.{action}",
        user_id=user.id,
        request=request,
        target_type="workflow_run",
        target_id=run.id,
    )
    await session.commit()
    await session.refresh(run)
    return run


@router.post("/workflow-runs/{run_id}/cancel", response_model=RunOut)
async def cancel(
    run_id: uuid.UUID, request: Request, user: CurrentUser, session: SessionDep
) -> WorkflowRun:
    return await _run_action(
        session, request, user, run_id, "cancel", lambda r: cancel_run(session, r)
    )


@router.post("/workflow-runs/{run_id}/pause", response_model=RunOut)
async def pause(
    run_id: uuid.UUID, request: Request, user: CurrentUser, session: SessionDep
) -> WorkflowRun:
    return await _run_action(
        session, request, user, run_id, "pause", lambda r: pause_run(session, r)
    )


@router.post("/workflow-runs/{run_id}/resume", response_model=RunOut)
async def resume(
    run_id: uuid.UUID, body: RunResume, request: Request, user: CurrentUser, session: SessionDep
) -> WorkflowRun:
    return await _run_action(
        session,
        request,
        user,
        run_id,
        "resume",
        lambda r: resume_run(session, r, budget_limit_usd=body.budget_limit_usd),
    )
