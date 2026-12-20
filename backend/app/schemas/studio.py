"""API schemas for the studio's dashboard in the portal."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.studio.production import Report


class TickOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    action: str
    key: str
    channel: str
    title: str
    video_id: str | None
    short_id: str | None
    privacy: str
    status: str
    error: str | None
    requested_at: datetime
    done_at: datetime | None


class StudioOut(BaseModel):
    production: dict[str, Any] | None = None
    connected: bool
    key_hint: str | None = None
    last_sync_at: datetime | None = None
    snapshot_at: datetime | None = None
    # True when the studio hasn't been in touch for a while: the laptop is off or asleep.
    stale: bool = False
    stale_after_minutes: int
    dashboard: dict[str, Any] | None = None
    ticks: list[TickOut] = []


class KeyOut(BaseModel):
    # Shown once. Only its hash is kept.
    key: str
    key_hint: str
    portal_url: str


class TickIn(BaseModel):
    key: str = Field(min_length=2, max_length=120)
    video: str | None = Field(default=None, max_length=300)
    short: str | None = Field(default=None, max_length=300)
    privacy: Literal["public", "unlisted", "private"] = "public"


class UndoIn(BaseModel):
    key: str = Field(min_length=2, max_length=120)


class TickResult(BaseModel):
    id: uuid.UUID
    ok: bool
    error: str | None = Field(default=None, max_length=500)


class SyncIn(BaseModel):
    production: list[Report] | None = Field(None, max_length=50)
    version: str | None = Field(default=None, max_length=40)
    # Left out when nothing changed since the last one the studio sent: the call then only
    # reports tick results and collects new ticks.
    snapshot: dict[str, Any] | None = None
    results: list[TickResult] = Field(default_factory=list, max_length=200)


class SyncTick(BaseModel):
    id: uuid.UUID
    action: str
    key: str
    channel: str
    title: str
    video: str | None
    short: str | None
    privacy: str


class SyncOut(BaseModel):
    production: dict[str, Any] | None = None
    ticks: list[SyncTick]
    every_seconds: int
