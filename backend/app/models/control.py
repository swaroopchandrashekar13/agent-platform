"""User controls: emergency stop, routing preferences, alert thresholds and notifications."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._common import Timestamps, UUIDPk, utcnow


class UserSettings(Timestamps, Base):
    """One row per user. Created on first use with safe defaults."""

    __tablename__ = "user_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # Emergency stop: no model calls, tool calls or new runs while this is on.
    agents_halted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    halted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    halt_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Model routing preferences, applied on top of the budget guard.
    local_only: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    blocked_providers: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    blocked_models: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    # task type -> catalog model id tried first for that task type.
    preferred_models: Mapped[dict[str, str]] = mapped_column(JSON, default=dict, nullable=False)
    # Budget alert thresholds, percent of the daily and monthly limits.
    alert_thresholds: Mapped[list[int]] = mapped_column(
        JSON, default=lambda: [50, 80, 100], nullable=False
    )


class SystemControl(Base):
    """Deployment-wide switches set by an admin (for example the global emergency stop)."""

    __tablename__ = "system_controls"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class Notification(UUIDPk, Base):
    """In-app notifications (budget alerts, approvals waiting, runs paused, security events).

    `dedupe_key` makes alerts idempotent: the same threshold in the same period is only
    raised once, however many calls cross it.
    """

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "dedupe_key", name="uq_notifications_user_dedupe"),
        Index("ix_notifications_user_created", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), default="info", nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Dashboard path such as "/runs/<id>" or "/approvals".
    link: Mapped[str | None] = mapped_column(String(300), nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(200), nullable=False)
    data: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
