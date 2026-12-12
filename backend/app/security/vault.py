"""Encrypted secret vault (Fernet). Values are decrypted only inside server-side tools."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Secret


class VaultUnavailable(Exception):
    """No encryption key is configured, so secrets can't be stored or read."""


class SecretNotFound(Exception):
    pass


@lru_cache
def _cipher(raw_keys: str) -> MultiFernet:
    keys = [k.strip() for k in raw_keys.split(",") if k.strip()]
    try:
        return MultiFernet([Fernet(k.encode()) for k in keys])
    except (ValueError, TypeError) as exc:
        raise VaultUnavailable("TRACEFORGE_SECRETS_KEY is not a valid Fernet key") from exc


def cipher() -> MultiFernet:
    key = get_settings().secrets_key
    if key is None or not key.get_secret_value().strip():
        raise VaultUnavailable(
            "The secret vault is off: set TRACEFORGE_SECRETS_KEY to store credentials."
        )
    return _cipher(key.get_secret_value())


def encrypt(value: str) -> bytes:
    return cipher().encrypt(value.encode())


def decrypt(token: bytes) -> str:
    try:
        return cipher().decrypt(token).decode()
    except InvalidToken as exc:
        raise VaultUnavailable("A stored secret can't be decrypted with the current key") from exc


async def read_secret(session: AsyncSession, owner_id: uuid.UUID, name: str) -> str:
    """Server-side only. Never return this value from an API or put it in a prompt."""
    secret = (
        await session.execute(
            select(Secret).where(Secret.owner_id == owner_id, Secret.name == name)
        )
    ).scalar_one_or_none()
    if secret is None:
        raise SecretNotFound(f"No secret named '{name}'")
    value = decrypt(secret.ciphertext)
    secret.last_used_at = datetime.now(UTC)
    return value
