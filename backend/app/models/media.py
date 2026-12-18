"""Phase 5 data: video projects, their media files, the YouTube connection and video stats.

A video project is made by the YouTube pipeline workflow: research, script, voice-over, render,
thumbnail. Files live on the server's media volume (TRACEFORGE_MEDIA_ROOT), one folder per
user, and are only served to their owner. Publishing is a separate, approved step: nothing is
uploaded to YouTube by the pipeline itself.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._common import Timestamps, UUIDPk, utcnow


class VideoStatus(enum.StrEnum):
    draft = "draft"  # created, script not saved yet
    scripted = "scripted"  # script and scenes saved
    voiced = "voiced"  # voice-over made
    rendered = "rendered"  # video file made
    ready = "ready"  # video and thumbnail ready to publish
    publish_requested = "publish_requested"  # waiting for the user's approval
    published = "published"
    failed = "failed"


class Privacy(enum.StrEnum):
    private = "private"
    unlisted = "unlisted"
    public = "public"


class VideoProject(UUIDPk, Timestamps, Base):
    __tablename__ = "video_projects"
    __table_args__ = (Index("ix_video_projects_owner_created", "owner_id", "created_at"),)

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # The pipeline run that made it, and the most recent publish run.
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    publish_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    topic: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default=VideoStatus.draft, nullable=False)
    # Metadata shown on YouTube. The user can edit all of it before publishing.
    title: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    tags: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    category_id: Mapped[str] = mapped_column(String(10), default="27", nullable=False)  # Education
    privacy: Mapped[str] = mapped_column(String(20), default=Privacy.private, nullable=False)
    made_for_kids: Mapped[bool] = mapped_column(default=False, nullable=False)
    # Script as approved, and the scenes it was split into:
    # [{"heading", "narration", "on_screen", "seconds"}]
    script: Mapped[str] = mapped_column(Text, default="", nullable=False)
    scenes: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    voice: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    # True when any part (script, metadata) came from the offline demo model.
    is_demo: Mapped[bool] = mapped_column(default=False, nullable=False)
    youtube_video_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class AssetKind(enum.StrEnum):
    voiceover = "voiceover"
    video = "video"
    thumbnail = "thumbnail"
    subtitles = "subtitles"
    scene_image = "scene_image"


class MediaAsset(UUIDPk, Base):
    __tablename__ = "media_assets"
    __table_args__ = (Index("ix_media_assets_video_kind", "video_id", "kind"),)

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    video_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("video_projects.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    # Path relative to the media root; never shown to the browser.
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(80), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # How it was made, e.g. {"engine": "flite", "voice": "slt"}.
    meta: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_demo: Mapped[bool] = mapped_column(default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class YouTubeConnection(UUIDPk, Timestamps, Base):
    """The user's linked YouTube channel. The OAuth refresh token is in the secret vault
    (secret "youtube_refresh_token"); this row only holds what is safe to show."""

    __tablename__ = "youtube_connections"
    __table_args__ = (UniqueConstraint("owner_id", name="uq_youtube_connections_owner"),)

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    channel_id: Mapped[str] = mapped_column(String(40), nullable=False)
    channel_title: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    scopes: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class VideoStats(UUIDPk, Base):
    """One snapshot of a published video's numbers, read from YouTube."""

    __tablename__ = "video_stats"
    __table_args__ = (Index("ix_video_stats_video_captured", "video_id", "captured_at"),)

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    video_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("video_projects.id", ondelete="CASCADE"), nullable=False
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    views: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    likes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    comments: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    # From the YouTube Analytics API, when the connection has that scope.
    watch_minutes: Mapped[float | None] = mapped_column(Float, nullable=True)
    average_view_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    subscribers_gained: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(String(40), default="youtube_data_api", nullable=False)
