from __future__ import annotations

import enum
import uuid
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._common import Timestamps, UUIDPk


class AgentStatus(enum.StrEnum):
    active = "active"
    inactive = "inactive"


class Agent(UUIDPk, Timestamps, Base):
    """A configured AI employee. Config lives in the database, so new agents need no deploy."""

    __tablename__ = "agents"
    __table_args__ = (UniqueConstraint("owner_id", "name", name="uq_agents_owner_name"),)

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    department: Mapped[str] = mapped_column(String(120), default="General", nullable=False)
    # A catalog model id such as "ollama/llama3.2", or "auto" for routed selection.
    model: Mapped[str] = mapped_column(String(200), default="auto", nullable=False)
    task_type: Mapped[str] = mapped_column(String(40), default="general", nullable=False)
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    tools: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    memory_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    max_iterations: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    # Monthly USD cap for this agent's model usage.
    budget_limit_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), default=Decimal("0.50"), nullable=False
    )
    approval_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    status: Mapped[AgentStatus] = mapped_column(
        Enum(AgentStatus, name="agent_status", values_callable=lambda e: [m.value for m in e]),
        default=AgentStatus.active,
        nullable=False,
    )
    template_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
