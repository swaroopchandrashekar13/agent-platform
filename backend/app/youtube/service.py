"""YouTube connection helpers: the signed OAuth state, tokens in the vault, the channel row."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import YouTubeConnection
from app.security.vault import SecretNotFound, VaultUnavailable, read_secret
from app.youtube.client import YouTubeError, get_client

TOKEN_SECRET = "youtube_refresh_token"  # noqa: S105 - vault entry name
API_KEY_SECRET = "youtube_api_key"  # noqa: S105 - vault entry name
STATE_TYPE = "youtube_oauth"


def make_state(user_id: uuid.UUID) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "typ": STATE_TYPE,
        "iat": now,
        "exp": now + timedelta(minutes=10),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, s.resolved_jwt_secret(), algorithm=s.jwt_algorithm)


def read_state(state: str) -> uuid.UUID:
    s = get_settings()
    try:
        payload = jwt.decode(
            state,
            s.resolved_jwt_secret(),
            algorithms=[s.jwt_algorithm],
            options={"require": ["sub", "exp"]},
        )
    except jwt.PyJWTError as exc:
        raise YouTubeError("The YouTube sign-in link expired or isn't valid; try again") from exc
    if payload.get("typ") != STATE_TYPE:
        raise YouTubeError("The YouTube sign-in link isn't valid; try again")
    return uuid.UUID(payload["sub"])


async def get_connection(session: AsyncSession, owner_id: uuid.UUID) -> YouTubeConnection | None:
    return (
        await session.execute(
            select(YouTubeConnection).where(YouTubeConnection.owner_id == owner_id)
        )
    ).scalar_one_or_none()


async def access_token_for(session: AsyncSession, owner_id: uuid.UUID) -> str:
    try:
        refresh = await read_secret(session, owner_id, TOKEN_SECRET)
    except SecretNotFound as exc:
        raise YouTubeError("Connect your YouTube channel first (Videos page)") from exc
    except VaultUnavailable as exc:
        raise YouTubeError(str(exc)) from exc
    return await get_client().access_token(refresh)
