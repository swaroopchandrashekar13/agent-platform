"""Approvals, notifications, the emergency stop and routing controls."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select, update

from app.api.deps import CurrentUser, GatewayDep, SessionDep, require_admin
from app.control import approvals as decisions
from app.control.halt import resume_agents, set_global_halt, stop_all
from app.control.settings import get_or_create_settings, global_halt, load_controls
from app.core.config import get_settings
from app.gateway.budget import get_or_create_policy
from app.gateway.router import TASK_TYPES, plan_route
from app.models import (
    OPEN_RUN_STATUSES,
    Agent,
    ApprovalRequest,
    ApprovalStatus,
    Notification,
    UsageRecord,
    UsageStatus,
    User,
    Workflow,
    WorkflowRun,
)
from app.orchestrator.service import WorkflowError
from app.schemas.control import (
    ApprovalDecision,
    ApprovalOut,
    ControlSettings,
    ControlSettingsUpdate,
    ControlStatus,
    GlobalHaltRequest,
    ModelStat,
    NotificationList,
    NotificationOut,
    RevisionRequest,
    RouteCandidate,
    RoutePreview,
    StopAllRequest,
)
from app.security.audit import audit

router = APIRouter(tags=["control"])


# ---------- approvals ----------


async def _approval_out(session, approvals: list[ApprovalRequest]) -> list[ApprovalOut]:
    agent_ids = {a.agent_id for a in approvals if a.agent_id}
    run_ids = {a.run_id for a in approvals if a.run_id}
    agents = (
        dict(
            (
                await session.execute(select(Agent.id, Agent.name).where(Agent.id.in_(agent_ids)))
            ).all()
        )
        if agent_ids
        else {}
    )
    workflows = (
        dict(
            (
                await session.execute(
                    select(WorkflowRun.id, Workflow.name)
                    .join(Workflow, Workflow.id == WorkflowRun.workflow_id)
                    .where(WorkflowRun.id.in_(run_ids))
                )
            ).all()
        )
        if run_ids
        else {}
    )
    return [
        ApprovalOut.model_validate(a).model_copy(
            update={"agent_name": agents.get(a.agent_id), "workflow_name": workflows.get(a.run_id)}
        )
        for a in approvals
    ]


@router.get("/approvals", response_model=list[ApprovalOut])
async def list_approvals(
    user: CurrentUser,
    session: SessionDep,
    status: str | None = Query(default=None),
    run_id: uuid.UUID | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[ApprovalOut]:
    stmt = select(ApprovalRequest).where(ApprovalRequest.user_id == user.id)
    if status:
        stmt = stmt.where(ApprovalRequest.status == status)
    if run_id:
        stmt = stmt.where(ApprovalRequest.run_id == run_id)
    rows = list(
        (
            await session.execute(stmt.order_by(ApprovalRequest.created_at.desc()).limit(limit))
        ).scalars()
    )
    return await _approval_out(session, rows)


async def _owned_approval(session, user, approval_id: uuid.UUID) -> ApprovalRequest:
    approval = (
        await session.execute(
            select(ApprovalRequest)
            .where(ApprovalRequest.id == approval_id, ApprovalRequest.user_id == user.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if approval is None:
        raise HTTPException(status_code=404, detail="Approval request not found")
    return approval


@router.get("/approvals/{approval_id}", response_model=ApprovalOut)
async def get_approval(
    approval_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> ApprovalOut:
    approval = await _owned_approval(session, user, approval_id)
    return (await _approval_out(session, [approval]))[0]


async def _decide(session, request, user, approval_id, action: str, fn) -> ApprovalOut:
    approval = await _owned_approval(session, user, approval_id)
    try:
        await fn(approval)
    except WorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from None
    audit(
        session,
        action=f"approval.{action}",
        user_id=user.id,
        request=request,
        target_type="approval",
        target_id=approval.id,
        detail={"kind": approval.kind, "tool": approval.tool_name, "run_id": str(approval.run_id)},
    )
    await session.commit()
    return (await _approval_out(session, [approval]))[0]


@router.post("/approvals/{approval_id}/approve", response_model=ApprovalOut)
async def approve_request(
    approval_id: uuid.UUID,
    body: ApprovalDecision,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
) -> ApprovalOut:
    return await _decide(
        session,
        request,
        user,
        approval_id,
        "approved_with_edits" if body.edited_payload is not None else "approved",
        lambda a: decisions.approve(
            session, a, user.id, edited_payload=body.edited_payload, note=body.note
        ),
    )


@router.post("/approvals/{approval_id}/reject", response_model=ApprovalOut)
async def reject_request(
    approval_id: uuid.UUID,
    body: ApprovalDecision,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
) -> ApprovalOut:
    return await _decide(
        session,
        request,
        user,
        approval_id,
        "rejected",
        lambda a: decisions.reject(session, a, user.id, note=body.note),
    )


@router.post("/approvals/{approval_id}/revise", response_model=ApprovalOut)
async def revise_request(
    approval_id: uuid.UUID,
    body: RevisionRequest,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
) -> ApprovalOut:
    return await _decide(
        session,
        request,
        user,
        approval_id,
        "revision_requested",
        lambda a: decisions.request_revision(session, a, user.id, feedback=body.feedback),
    )


# ---------- notifications ----------


@router.get("/notifications", response_model=NotificationList)
async def list_notifications(
    user: CurrentUser,
    session: SessionDep,
    unread_only: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
) -> NotificationList:
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    items = list(
        (
            await session.execute(stmt.order_by(Notification.created_at.desc()).limit(limit))
        ).scalars()
    )
    unread = (
        await session.execute(
            select(func.count(Notification.id)).where(
                Notification.user_id == user.id, Notification.read_at.is_(None)
            )
        )
    ).scalar_one()
    return NotificationList(unread=unread, items=[NotificationOut.model_validate(n) for n in items])


@router.post("/notifications/{notification_id}/read", status_code=204)
async def mark_read(notification_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> None:
    await session.execute(
        update(Notification)
        .where(Notification.id == notification_id, Notification.user_id == user.id)
        .values(read_at=datetime.now(UTC))
    )
    await session.commit()


@router.post("/notifications/read-all", status_code=204)
async def mark_all_read(user: CurrentUser, session: SessionDep) -> None:
    await session.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
    )
    await session.commit()


# ---------- emergency stop ----------


async def _status(session, user: User) -> ControlStatus:
    settings = await get_or_create_settings(session, user.id)
    glob = await global_halt(session)

    async def count(stmt) -> int:
        return (await session.execute(stmt)).scalar_one()

    return ControlStatus(
        agents_halted=settings.agents_halted,
        halted_at=settings.halted_at,
        halt_reason=settings.halt_reason,
        global_halt=glob is not None,
        global_halt_reason=(glob or {}).get("reason"),
        pending_approvals=await count(
            select(func.count(ApprovalRequest.id)).where(
                ApprovalRequest.user_id == user.id,
                ApprovalRequest.status == ApprovalStatus.pending,
            )
        ),
        open_runs=await count(
            select(func.count(WorkflowRun.id)).where(
                WorkflowRun.user_id == user.id, WorkflowRun.status.in_(OPEN_RUN_STATUSES)
            )
        ),
        unread_notifications=await count(
            select(func.count(Notification.id)).where(
                Notification.user_id == user.id, Notification.read_at.is_(None)
            )
        ),
    )


@router.get("/control/status", response_model=ControlStatus)
async def control_status(user: CurrentUser, session: SessionDep) -> ControlStatus:
    status = await _status(session, user)
    await session.commit()
    return status


@router.post("/control/stop-all", response_model=ControlStatus)
async def stop_all_agents(
    body: StopAllRequest, request: Request, user: CurrentUser, session: SessionDep
) -> ControlStatus:
    counts = await stop_all(session, user.id, body.reason)
    audit(
        session,
        action="control.stop_all",
        user_id=user.id,
        request=request,
        detail={**counts, "reason": body.reason},
    )
    await session.commit()
    return await _status(session, user)


@router.post("/control/resume", response_model=ControlStatus)
async def resume_all_agents(
    request: Request, user: CurrentUser, session: SessionDep
) -> ControlStatus:
    await resume_agents(session, user.id)
    audit(session, action="control.resume", user_id=user.id, request=request)
    await session.commit()
    return await _status(session, user)


@router.post("/admin/halt", response_model=ControlStatus)
async def admin_global_halt(
    body: GlobalHaltRequest,
    request: Request,
    session: SessionDep,
    admin: User = Depends(require_admin),
) -> ControlStatus:
    counts = await set_global_halt(session, admin.id, body.on, body.reason)
    audit(
        session,
        action="admin.global_halt" if body.on else "admin.global_resume",
        user_id=admin.id,
        request=request,
        detail={**counts, "reason": body.reason},
    )
    await session.commit()
    return await _status(session, admin)


# ---------- routing settings ----------


@router.get("/settings/controls", response_model=ControlSettings)
async def get_control_settings(user: CurrentUser, session: SessionDep) -> ControlSettings:
    settings = await get_or_create_settings(session, user.id)
    await session.commit()
    return ControlSettings.model_validate(settings)


@router.put("/settings/controls", response_model=ControlSettings)
async def update_control_settings(
    body: ControlSettingsUpdate,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    gateway: GatewayDep,
) -> ControlSettings:
    changes = body.model_dump(exclude_unset=True)
    known_models = {s.id for s in gateway.catalog.all()}
    if changes.get("blocked_providers") is not None:
        unknown = set(changes["blocked_providers"]) - set(gateway.providers)
        if unknown:
            raise HTTPException(422, detail=f"Unknown provider(s): {', '.join(sorted(unknown))}")
    if changes.get("blocked_models") is not None:
        unknown = set(changes["blocked_models"]) - known_models
        if unknown:
            raise HTTPException(422, detail=f"Unknown model(s): {', '.join(sorted(unknown))}")
    if changes.get("preferred_models") is not None:
        for task, model in changes["preferred_models"].items():
            if task not in TASK_TYPES:
                raise HTTPException(422, detail=f"Unknown task type '{task}'")
            if model not in known_models:
                raise HTTPException(422, detail=f"Unknown model '{model}'")
    settings = await get_or_create_settings(session, user.id)
    for field, value in changes.items():
        if value is not None:
            setattr(settings, field, value)
    audit(
        session,
        action="settings.controls_updated",
        user_id=user.id,
        request=request,
        detail=changes,
    )
    await session.commit()
    return ControlSettings.model_validate(settings)


@router.get("/routing/preview", response_model=RoutePreview)
async def routing_preview(
    user: CurrentUser,
    session: SessionDep,
    gateway: GatewayDep,
    task_type: str = Query(default="general"),
) -> RoutePreview:
    if task_type not in TASK_TYPES:
        raise HTTPException(422, detail=f"task_type must be one of {', '.join(TASK_TYPES)}")
    controls = await load_controls(session, user.id)
    policy = await get_or_create_policy(session, user.id)
    await session.commit()
    plan = plan_route(
        gateway.catalog, task_type, include_demo=gateway.demo_enabled, prefs=controls.prefs
    )
    paid_global = get_settings().paid_calls_enabled
    out = []
    for spec in plan.candidates:
        provider = gateway.providers.get(spec.provider)
        note = None
        if provider is None or not provider.is_configured():
            note = "provider not configured"
        elif spec.is_paid and not (paid_global and policy.paid_calls_enabled):
            note = "paid calls are off, so the budget guard will skip it"
        elif gateway.breaker.is_open(spec.id):
            note = "skipped for now after repeated errors"
        elif spec.provider == "demo":
            note = "last resort: labelled demo output, no AI model"
        out.append(
            RouteCandidate(
                model=spec.id,
                provider=spec.provider,
                is_paid=spec.is_paid,
                usable_now=note is None or spec.provider == "demo",
                note=note,
            )
        )
    return RoutePreview(
        task_type=task_type,
        preferred=plan.preferred,
        candidates=out,
        excluded=[{"model": m, "reason": r} for m, r in plan.excluded],
    )


@router.get("/models/stats", response_model=list[ModelStat])
async def model_stats(
    user: CurrentUser,
    session: SessionDep,
    gateway: GatewayDep,
    days: int = Query(default=7, ge=1, le=90),
) -> list[ModelStat]:
    since = datetime.now(UTC) - timedelta(days=days)
    failed = UsageRecord.status == UsageStatus.failed
    rows = (
        await session.execute(
            select(
                UsageRecord.model,
                UsageRecord.provider,
                func.count(UsageRecord.id),
                func.count(UsageRecord.id).filter(failed),
                func.avg(UsageRecord.latency_ms),
                func.percentile_cont(0.5).within_group(UsageRecord.latency_ms),
                func.percentile_cont(0.95).within_group(UsageRecord.latency_ms),
                func.coalesce(func.sum(UsageRecord.prompt_tokens).filter(~failed), 0),
                func.coalesce(func.sum(UsageRecord.completion_tokens).filter(~failed), 0),
                func.coalesce(func.sum(UsageRecord.cost_usd).filter(~failed), 0),
            )
            .where(UsageRecord.user_id == user.id, UsageRecord.created_at >= since)
            .group_by(UsageRecord.model, UsageRecord.provider)
            .order_by(func.count(UsageRecord.id).desc())
        )
    ).all()

    def ms(v) -> int | None:
        return None if v is None else int(v)

    return [
        ModelStat(
            model=m,
            provider=p,
            calls=calls,
            failures=fails,
            error_rate=round(fails / calls, 4) if calls else 0.0,
            avg_latency_ms=ms(avg),
            p50_latency_ms=ms(p50),
            p95_latency_ms=ms(p95),
            prompt_tokens=pt,
            completion_tokens=ct,
            cost_usd=cost,
            circuit_open=gateway.breaker.is_open(m),
        )
        for m, p, calls, fails, avg, p50, p95, pt, ct, cost in rows
    ]
