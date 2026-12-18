"""Agent registry: the agents an orchestrator may assign work to.

Agents live in the database, so new ones are available to the orchestrator as soon as they
are created, with no deploy. Only the owner's active agents are ever offered.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Agent, AgentStatus


async def active_agents(session: AsyncSession, user_id: uuid.UUID) -> list[Agent]:
    stmt = (
        select(Agent)
        .where(Agent.owner_id == user_id, Agent.status == AgentStatus.active)
        .order_by(Agent.department, Agent.name)
    )
    return list((await session.execute(stmt)).scalars())


def capability_card(agent: Agent) -> dict:
    return {
        "id": str(agent.id),
        "name": agent.name,
        "role": agent.role,
        "department": agent.department,
        "description": agent.description,
        "task_type": agent.task_type,
        "model": agent.model,
        "tools": list(agent.tools),
        "approval_required": agent.approval_required,
    }


def describe_for_planner(agents: list[Agent]) -> str:
    lines = []
    for i, a in enumerate(agents, start=1):
        desc = " ".join(a.description.split())[:300]
        lines.append(f'{i}. name="{a.name}" role="{a.role}" department="{a.department}": {desc}')
    return "\n".join(lines)
