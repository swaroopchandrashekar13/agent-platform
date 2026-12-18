"""Refresh-token sessions with rotation and reuse detection."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Request, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import RefreshToken, User
from app.security.audit import audit, client_ip

COOKIE_NAME = "tf_refresh"
COOKIE_PATH = "/api/auth"


class SessionError(Exception):
    pass


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class Issued:
    token: str
    record: RefreshToken


async def issue(
    session: AsyncSession, user: User, request: Request | None, family_id: uuid.UUID | None = None
) -> Issued:
    raw = secrets.token_urlsafe(48)
    record = RefreshToken(
        user_id=user.id,
        family_id=family_id or uuid.uuid4(),
        token_hash=_hash(raw),
        expires_at=datetime.now(UTC) + timedelta(days=get_settings().refresh_token_days),
        ip=client_ip(request),
        user_agent=(request.headers.get("user-agent", "")[:300] if request else None),
    )
    session.add(record)
    await session.flush()
    return Issued(raw, record)


async def revoke_family(session: AsyncSession, family_id: uuid.UUID, reason: str) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC), revoked_reason=reason)
    )


async def revoke_all(session: AsyncSession, user_id: uuid.UUID, reason: str) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC), revoked_reason=reason)
    )


async def rotate(session: AsyncSession, raw: str, request: Request | None) -> tuple[User, Issued]:
    record = (
        await session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == _hash(raw)).with_for_update()
        )
    ).scalar_one_or_none()
    now = datetime.now(UTC)
    if record is None:
        raise SessionError("Unknown session")
    if record.revoked_at is not None:
        if record.revoked_reason == "rotated":
            # A token that was already exchanged came back: someone has a copy.
            await revoke_family(session, record.family_id, "reuse_detected")
            audit(
                session,
                action="auth.refresh_reuse_detected",
                user_id=record.user_id,
                request=request,
                outcome="denied",
                target_type="session",
                target_id=record.family_id,
            )
            await session.commit()
        raise SessionError("Session ended")
    if record.expires_at <= now:
        raise SessionError("Session expired")
    user = await session.get(User, record.user_id)
    if user is None or not user.is_active:
        raise SessionError("Account inactive")
    new = await issue(session, user, request, family_id=record.family_id)
    record.revoked_at = now
    record.revoked_reason = "rotated"
    record.replaced_by = new.record.id
    record.last_used_at = now
    return user, new


async def end(session: AsyncSession, raw: str) -> RefreshToken | None:
    record = (
        await session.execute(select(RefreshToken).where(RefreshToken.token_hash == _hash(raw)))
    ).scalar_one_or_none()
    if record is not None:
        await revoke_family(session, record.family_id, "logout")
    return record


def set_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.refresh_token_days * 86400,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="strict",
        path=COOKIE_PATH,
    )


def clear_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        COOKIE_NAME,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="strict",
    )
