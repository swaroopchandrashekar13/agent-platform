"""Approval requests: the human checkpoint for sensitive outputs and actions."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._common import Timestamps, UUIDPk


class ApprovalStatus(enum.StrEnum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    revision_requested = "revision_requested"
    cancelled = "cancelled"  # the run was cancelled or everything was stopped


class ApprovalKind(enum.StrEnum):
    step_output = "step_output"  # a workflow step's output before others build on it
    tool_call = "tool_call"  # a tool call with side effects (send, publish, submit, ...)


class ApprovalRequest(UUIDPk, Timestamps, Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        Index("ix_approvals_user_status", "user_id", "status"),
        Index("ix_approvals_run_step", "run_id", "step_key"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="CASCADE"), nullable=True
    )
    step_key: Mapped[str | None] = mapped_column(String(60), nullable=True)
    graph_epoch: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agents.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default=ApprovalStatus.pending, nullable=False)
    risk: Mapped[str] = mapped_column(String(10), default="medium", nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    tool_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # step_output: {"output": "..."}; tool_call: {"args": {...}}
    payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    # Set when the user edits before approving; this is what gets used.
    edited_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    response_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # A consumed approval has been used once; a tool approval never authorises a second call.
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
