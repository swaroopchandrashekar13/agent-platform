"""Per-user control settings and the deployment-wide emergency stop."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SystemControl, UserSettings

GLOBAL_HALT = "global_halt"
LOCAL_PROVIDERS = frozenset({"ollama", "demo"})


async def get_or_create_settings(session: AsyncSession, user_id: uuid.UUID) -> UserSettings:
    settings = await session.get(UserSettings, user_id)
    if settings is None:
        settings = UserSettings(
            user_id=user_id,
            blocked_providers=[],
            blocked_models=[],
            preferred_models={},
            alert_thresholds=[50, 80, 100],
        )
        session.add(settings)
        await session.flush()
    return settings


async def global_halt(session: AsyncSession) -> dict | None:
    row = await session.get(SystemControl, GLOBAL_HALT)
    if row is not None and row.value.get("on"):
        return row.value
    return None


@dataclass
class RoutingPrefs:
    local_only: bool = False
    blocked_providers: frozenset[str] = frozenset()
    blocked_models: frozenset[str] = frozenset()
    preferred_models: dict[str, str] = field(default_factory=dict)


@dataclass
class Controls:
    halted_reason: str | None
    prefs: RoutingPrefs


async def load_controls(session: AsyncSession, user_id: uuid.UUID) -> Controls:
    halted = None
    glob = await global_halt(session)
    if glob is not None:
        halted = "An administrator stopped all agents on this deployment" + (
            f": {glob['reason']}" if glob.get("reason") else "."
        )
    settings = await session.get(UserSettings, user_id)
    if settings is None:
        return Controls(halted, RoutingPrefs())
    if halted is None and settings.agents_halted:
        halted = "You stopped all agents" + (
            f": {settings.halt_reason}" if settings.halt_reason else "."
        )
    return Controls(
        halted,
        RoutingPrefs(
            local_only=settings.local_only,
            blocked_providers=frozenset(settings.blocked_providers),
            blocked_models=frozenset(settings.blocked_models),
            preferred_models=dict(settings.preferred_models),
        ),
    )
