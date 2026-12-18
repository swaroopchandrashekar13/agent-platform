"""Phase 5 API schemas: videos, media files, YouTube connection and stats."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models import Privacy


class AssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    mime_type: str
    size_bytes: int
    duration_seconds: float | None
    width: int | None
    height: int | None
    is_demo: bool
    created_at: datetime
    # Short-lived signed link, so <video> and <img> tags can load the file.
    url: str = ""


class StatsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    captured_at: datetime
    views: int
    likes: int
    comments: int
    watch_minutes: float | None
    average_view_seconds: float | None
    subscribers_gained: int | None
    source: str


class VideoSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    topic: str
    title: str
    status: str
    privacy: str
    is_demo: bool
    duration_seconds: float | None
    youtube_video_id: str | None
    youtube_url: str | None = None
    thumbnail_url: str = ""
    latest_stats: StatsOut | None = None
    run_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class VideoOut(VideoSummaryOut):
    description: str
    tags: list[str]
    category_id: str
    made_for_kids: bool
    script: str
    scenes: list[dict]
    voice: str
    published_at: datetime | None
    error: str | None
    publish_run_id: uuid.UUID | None
    assets: list[AssetOut] = Field(default_factory=list)
    stats: list[StatsOut] = Field(default_factory=list)


class VideoUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=5_000)
    tags: list[str] | None = Field(default=None, max_length=30)
    category_id: str | None = Field(default=None, pattern=r"^\d{1,3}$")
    privacy: Privacy | None = None
    made_for_kids: bool | None = None


class PublishIn(BaseModel):
    # Scheduled publishing: uploaded as private, made public by YouTube at this time.
    publish_at: datetime | None = None


class PublishOut(BaseModel):
    run_id: uuid.UUID
    status: str
    message: str


class YouTubeStatus(BaseModel):
    oauth_configured: bool
    publishing_enabled: bool
    publishing_note: str | None
    connected: bool
    channel_id: str | None = None
    channel_title: str | None = None
    connected_at: datetime | None = None
    last_error: str | None = None
    api_key_saved: bool
    voice_engines: dict[str, bool]
    voices: dict[str, str]


class ConnectOut(BaseModel):
    url: str
