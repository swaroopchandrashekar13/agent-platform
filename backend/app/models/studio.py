"""The YouTube studio on the owner's own computer, seen from the portal.

The studio (github.com/swaroopchandrashekar13/yt-automation) makes the videos on the owner's
laptop. It sends the portal a copy of its four-channel dashboard every few minutes, signed with
a sync key that only the studio holds. The portal never connects to the laptop: everything goes
out from the laptop, so no port is opened there and no tunnel is needed.

"Mark as uploaded" ticks made in the portal wait here until the studio picks them up on its next
sync, applies them to its own records and reports back. The studio stays the only place a tick
is kept for good; the portal only passes it on. Nothing here talks to Creator OS or Fatal Flaws.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._common import Timestamps, UUIDPk, utcnow


class StudioLink(UUIDPk, Timestamps, Base):
    """One owner's studio: the hash of its sync key and the latest dashboard it sent."""

    __tablename__ = "studio_links"

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    # SHA-256 of the sync key. The key itself is shown once, when it is made, and never stored.
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    key_hint: Mapped[str] = mapped_column(String(8), nullable=False)
    # The studio's dashboard, already checked and trimmed by app.studio.snapshot.
    snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    production: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    snapshot_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    studio_version: Mapped[str | None] = mapped_column(String(40), nullable=True)


class TickAction(enum.StrEnum):
    mark = "mark"  # uploaded by hand: record it, with the links pasted in
    undo = "undo"  # take a tick back: the video goes back on the "To upload" list


class TickStatus(enum.StrEnum):
    pending = "pending"  # waiting for the studio's next sync
    applied = "applied"
    failed = "failed"  # the studio refused it; error says why
    cancelled = "cancelled"


class StudioTick(UUIDPk, Base):
    """A "Mark as uploaded" (or its undo) made in the portal, on its way to the studio."""

    __tablename__ = "studio_ticks"
    __table_args__ = (Index("ix_studio_ticks_owner_status", "owner_id", "status"),)

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(10), nullable=False)
    key: Mapped[str] = mapped_column(String(120), nullable=False)
    channel: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    video_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    short_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    privacy: Mapped[str] = mapped_column(String(10), default="public", nullable=False)
    status: Mapped[str] = mapped_column(String(12), default=TickStatus.pending, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
