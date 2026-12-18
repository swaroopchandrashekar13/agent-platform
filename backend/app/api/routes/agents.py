from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.agents.runtime import AgentInactiveError
from app.agents.service import agent_from_template
from app.agents.templates import TEMPLATES
from app.api.deps import CurrentUser, GatewayDep, RuntimeDep, SessionDep
from app.models import Agent, Execution
from app.schemas.agent import (
    AgentCreate,
    AgentOut,
    AgentRunRequest,
    AgentUpdate,
    TemplateOut,
)
from app.schemas.execution import ExecutionOut
from app.security.audit import audit

router = APIRouter(tags=["agents"])


async def _get_owned(session, user, agent_id: uuid.UUID) -> Agent:
    agent = await session.get(Agent, agent_id)
    if agent is None or agent.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent


def _check_model(gateway, model: str) -> None:
    if model != "auto" and gateway.catalog.get(model) is None:
        raise HTTPException(status_code=422, detail=f"Unknown model '{model}'")


async def _save(session, agent: Agent) -> Agent:
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=409, detail="You already have an agent with that name"
        ) from None
    await session.refresh(agent)
    return agent


@router.get("/agent-templates", response_model=list[TemplateOut])
async def list_templates(_: CurrentUser) -> list[TemplateOut]:
    return [
        TemplateOut(**{k: getattr(t, k) for k in TemplateOut.model_fields})
        for t in TEMPLATES.values()
    ]


@router.post("/agent-templates/{key}/install", response_model=AgentOut, status_code=201)
async def install_template(key: str, user: CurrentUser, session: SessionDep) -> Agent:
    tpl = TEMPLATES.get(key)
    if tpl is None:
        raise HTTPException(status_code=404, detail="Template not found")
    agent = agent_from_template(user.id, key)
    session.add(agent)
    return await _save(session, agent)


@router.get("/agents", response_model=list[AgentOut])
async def list_agents(user: CurrentUser, session: SessionDep) -> list[Agent]:
    rows = await session.execute(
        select(Agent).where(Agent.owner_id == user.id).order_by(Agent.created_at)
    )
    return list(rows.scalars())


@router.post("/agents", response_model=AgentOut, status_code=status.HTTP_201_CREATED)
async def create_agent(
    body: AgentCreate, user: CurrentUser, session: SessionDep, gateway: GatewayDep
) -> Agent:
    _check_model(gateway, body.model)
    agent = Agent(owner_id=user.id, **body.model_dump())
    session.add(agent)
    return await _save(session, agent)


@router.get("/agents/{agent_id}", response_model=AgentOut)
async def get_agent(agent_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Agent:
    return await _get_owned(session, user, agent_id)


@router.patch("/agents/{agent_id}", response_model=AgentOut)
async def update_agent(
    agent_id: uuid.UUID,
    body: AgentUpdate,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    gateway: GatewayDep,
) -> Agent:
    agent = await _get_owned(session, user, agent_id)
    changes = body.model_dump(exclude_unset=True)
    if "model" in changes:
        _check_model(gateway, changes["model"])
    for field, value in changes.items():
        setattr(agent, field, value)
    sensitive = {"tools", "approval_required", "budget_limit_usd", "status", "model"}
    if sensitive & changes.keys():
        audit(
            session,
            action="agent.permissions_changed",
            user_id=user.id,
            request=request,
            target_type="agent",
            target_id=agent.id,
            detail={k: str(v) for k, v in changes.items() if k in sensitive},
        )
    return await _save(session, agent)


@router.post("/agents/{agent_id}/clone", response_model=AgentOut, status_code=201)
async def clone_agent(agent_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Agent:
    src = await _get_owned(session, user, agent_id)
    base = f"{src.name} (copy)"
    names = set(
        (await session.execute(select(Agent.name).where(Agent.owner_id == user.id))).scalars()
    )
    name, n = base, 2
    while name in names:
        name, n = f"{base} {n}", n + 1
    clone = Agent(
        owner_id=user.id,
        name=name[:120],
        **{
            c: getattr(src, c)
            for c in (
                "role",
                "description",
                "department",
                "model",
                "task_type",
                "system_prompt",
                "tools",
                "memory_enabled",
                "max_iterations",
                "budget_limit_usd",
                "approval_required",
                "status",
                "template_key",
            )
        },
    )
    session.add(clone)
    return await _save(session, clone)


@router.delete("/agents/{agent_id}", status_code=204)
async def delete_agent(
    agent_id: uuid.UUID, request: Request, user: CurrentUser, session: SessionDep
) -> None:
    agent = await _get_owned(session, user, agent_id)
    audit(
        session,
        action="agent.deleted",
        user_id=user.id,
        request=request,
        target_type="agent",
        target_id=agent.id,
        detail={"name": agent.name},
    )
    await session.delete(agent)
    await session.commit()


@router.post("/agents/{agent_id}/run", response_model=ExecutionOut)
async def run_agent(
    agent_id: uuid.UUID,
    body: AgentRunRequest,
    user: CurrentUser,
    session: SessionDep,
    runtime: RuntimeDep,
) -> Execution:
    agent = await _get_owned(session, user, agent_id)
    try:
        return await runtime.run(session, agent=agent, user_id=user.id, input_text=body.input)
    except AgentInactiveError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
