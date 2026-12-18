"""Workflows: definitions, runs, step runs, agent-to-agent messages and the execution log.

Statuses are stored as short strings (validated by the StrEnums below) rather than PostgreSQL
enum types, so later phases can add states without an ALTER TYPE migration.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._common import Timestamps, UUIDPk, utcnow


class RunStatus(enum.StrEnum):
    queued = "queued"  # waiting in the task queue for a worker
    running = "running"  # claimed by a worker (lease_expires_at says until when)
    succeeded = "succeeded"
    failed = "failed"
    paused_budget = "paused_budget"  # a spending limit stopped a step; resumable
    awaiting_approval = "awaiting_approval"  # a step waits for the user's decision
    paused = "paused"  # paused by the user; resumable
    cancelled = "cancelled"


ACTIVE_RUN_STATUSES = (RunStatus.queued, RunStatus.running)
# Runs that are not finished: they still hold agents, approvals or budget.
OPEN_RUN_STATUSES = (
    RunStatus.queued,
    RunStatus.running,
    RunStatus.awaiting_approval,
    RunStatus.paused,
    RunStatus.paused_budget,
)
RESUMABLE_RUN_STATUSES = (
    RunStatus.failed,
    RunStatus.paused_budget,
    RunStatus.paused,
    RunStatus.cancelled,
)


class StepStatus(enum.StrEnum):
    pending = "pending"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    skipped = "skipped"  # a dependency did not succeed, or its condition was false
    paused_budget = "paused_budget"
    awaiting_approval = "awaiting_approval"  # output or tool call waits for the user's decision
    cancelled = "cancelled"


class Workflow(UUIDPk, Timestamps, Base):
    """A reusable multi-agent workflow: a validated DAG of steps, each run by one agent."""

    __tablename__ = "workflows"
    __table_args__ = (UniqueConstraint("owner_id", "name", name="uq_workflows_owner_name"),)

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # WorkflowDefinition (app/orchestrator/definition.py) as JSON.
    definition: Mapped[dict] = mapped_column(JSON, nullable=False)
    # Per-run spending cap in USD applied to every run of this workflow.
    budget_limit_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), default=Decimal("1.00"), nullable=False
    )
    # "manual", "template:<key>", "planner:model" or "planner:rules".
    source: Mapped[str] = mapped_column(String(80), default="manual", nullable=False)
    objective: Mapped[str | None] = mapped_column(Text, nullable=True)


class WorkflowRun(UUIDPk, Timestamps, Base):
    """One execution of a workflow. Doubles as the task-queue entry for workers."""

    __tablename__ = "workflow_runs"
    __table_args__ = (Index("ix_workflow_runs_queue", "status", "lease_expires_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workflows.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(30), default=RunStatus.queued, nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    # Snapshot of the definition at enqueue time, so editing the workflow can't change a run.
    definition: Mapped[dict] = mapped_column(JSON, nullable=False)
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    budget_limit_usd: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"), nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_demo_output: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Queue / recovery bookkeeping.
    priority: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    claims: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    worker_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Bumped on a manual resume; the LangGraph thread id is "<run id>:<epoch>".
    graph_epoch: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Steps that have not started stay pending; running steps finish their current call.
    pause_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkflowStepRun(UUIDPk, Timestamps, Base):
    """State of one step inside one run. A succeeded row is never re-executed."""

    __tablename__ = "workflow_step_runs"
    __table_args__ = (UniqueConstraint("run_id", "step_key", name="uq_step_runs_run_step"),)

    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    step_key: Mapped[str] = mapped_column(String(60), nullable=False)
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agents.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(30), default=StepStatus.pending, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    execution_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_demo_output: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentMessage(UUIDPk, Base):
    """Agent-to-agent message inside a run (hand-offs, revision feedback, notes)."""

    __tablename__ = "agent_messages"

    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    from_step: Mapped[str | None] = mapped_column(String(60), nullable=True)  # None = orchestrator
    from_agent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agents.id", ondelete="SET NULL"), nullable=True
    )
    to_step: Mapped[str | None] = mapped_column(String(60), nullable=True)  # None = broadcast
    kind: Mapped[str] = mapped_column(String(30), nullable=False)  # handoff | feedback | note
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class WorkflowEvent(Base):
    """Append-only execution log for a run. `id` is a monotonically increasing cursor."""

    __tablename__ = "workflow_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    step_key: Mapped[str | None] = mapped_column(String(60), nullable=True)
    level: Mapped[str] = mapped_column(String(10), default="info", nullable=False)
    event: Mapped[str] = mapped_column(String(80), nullable=False)
    message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    data: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
