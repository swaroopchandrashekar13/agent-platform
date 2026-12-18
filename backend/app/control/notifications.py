"""In-app notifications. Inserts are idempotent per (user, dedupe_key)."""

from __future__ import annotations

import uuid

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification


async def notify(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    kind: str,
    title: str,
    dedupe_key: str,
    body: str = "",
    severity: str = "info",
    link: str | None = None,
    data: dict | None = None,
) -> bool:
    """Add a notification unless one with the same dedupe key exists. Returns True if added."""
    result = await session.execute(
        insert(Notification)
        .values(
            id=uuid.uuid4(),
            user_id=user_id,
            kind=kind,
            severity=severity,
            title=title[:200],
            body=body,
            link=link,
            dedupe_key=dedupe_key[:200],
            data=data or {},
        )
        .on_conflict_do_nothing(constraint="uq_notifications_user_dedupe")
    )
    return bool(result.rowcount)
