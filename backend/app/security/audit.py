"""Audit trail helpers. Records who did what, never secret values."""

from __future__ import annotations

import re
import uuid
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models import AuditLog

log = get_logger(__name__)

_SENSITIVE_KEY = re.compile(r"pass|secret|token|key|credential|authorization|cookie", re.I)


def redact(value: Any) -> Any:
    """Drop values under keys that look sensitive, recursively."""
    if isinstance(value, dict):
        return {
            k: ("[redacted]" if _SENSITIVE_KEY.search(str(k)) else redact(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str) and len(value) > 500:
        return value[:500] + "…"
    return value


def client_ip(request: Request | None) -> str | None:
    if request is None:
        return None
    if get_settings().trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            # Each proxy appends the address it saw, so only the last `proxy_hops` entries were
            # written by proxies we run. Anything further left came from the client and can be
            # forged, so it is never used.
            parts = [p.strip() for p in forwarded.split(",") if p.strip()]
            hops = max(1, get_settings().proxy_hops)
            if len(parts) >= hops:
                return parts[-hops][:64]
    return request.client.host if request.client else None


def audit(
    session: AsyncSession,
    *,
    action: str,
    user_id: uuid.UUID | None,
    request: Request | None = None,
    outcome: str = "success",
    target_type: str | None = None,
    target_id: Any = None,
    detail: dict | None = None,
) -> AuditLog:
    """Add an audit record to the session (committed with the caller's transaction)."""
    entry = AuditLog(
        user_id=user_id,
        action=action,
        outcome=outcome,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        detail=redact(detail or {}),
        ip=client_ip(request),
        user_agent=(request.headers.get("user-agent", "")[:300] if request else None),
    )
    session.add(entry)
    log.info(
        "audit",
        action=action,
        outcome=outcome,
        user_id=str(user_id) if user_id else None,
        target_type=target_type,
        target_id=entry.target_id,
    )
    return entry
