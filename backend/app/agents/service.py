"""Agent helpers shared by API routes and the orchestrator."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.templates import TEMPLATES
from app.models import Agent


def agent_from_template(owner_id: uuid.UUID, key: str, *, name: str | None = None) -> Agent:
    tpl = TEMPLATES[key]
    return Agent(
        owner_id=owner_id,
        name=name or tpl.name,
        role=tpl.role,
        description=tpl.description,
        department=tpl.department,
        model=tpl.model,
        task_type=tpl.task_type,
        system_prompt=tpl.system_prompt,
        tools=list(tpl.tools),
        max_iterations=tpl.max_iterations,
        budget_limit_usd=tpl.budget_limit_usd,
        approval_required=tpl.approval_required,
        template_key=tpl.key,
    )


async def get_or_install_template_agent(
    session: AsyncSession, owner_id: uuid.UUID, key: str, tools: set[str] | None = None
) -> Agent:
    """Reuse the owner's agent installed from this template, or install it (caller commits).

    An installed agent is reused only if it still has every tool the workflow needs; if the
    user took a tool away, a fresh copy is installed rather than changing their agent.
    """
    candidates = (
        await session.execute(
            select(Agent)
            .where(Agent.owner_id == owner_id, Agent.template_key == key)
            .order_by(Agent.created_at)
        )
    ).scalars()
    for existing in candidates:
        if (tools or set()) <= set(existing.tools or []):
            return existing
    names = set(
        (await session.execute(select(Agent.name).where(Agent.owner_id == owner_id))).scalars()
    )
    name, n = TEMPLATES[key].name, 2
    while name in names:
        name, n = f"{TEMPLATES[key].name} {n}", n + 1
    agent = agent_from_template(owner_id, key, name=name)
    session.add(agent)
    await session.flush()
    return agent
