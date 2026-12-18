"""Audit log, secret vault, tool registry and tool-call history."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, SessionDep
from app.models import AuditLog, Secret, ToolCall, UserRole
from app.schemas.control import (
    AuditOut,
    SecretCreate,
    SecretOut,
    SecretUpdate,
    ToolCallOut,
    ToolOut,
)
from app.security.audit import audit
from app.security.vault import VaultUnavailable, encrypt
from app.tools.registry import get_registry

router = APIRouter(tags=["security"])


@router.get("/audit", response_model=list[AuditOut])
async def list_audit(
    user: CurrentUser,
    session: SessionDep,
    all_users: bool = False,
    action: str | None = None,
    before_id: int | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[AuditLog]:
    stmt = select(AuditLog)
    if all_users:
        if user.role != UserRole.admin:
            raise HTTPException(status_code=403, detail="Admin only")
    else:
        stmt = stmt.where(AuditLog.user_id == user.id)
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action))
    if before_id:
        stmt = stmt.where(AuditLog.id < before_id)
    return list((await session.execute(stmt.order_by(AuditLog.id.desc()).limit(limit))).scalars())


@router.get("/secrets", response_model=list[SecretOut])
async def list_secrets(user: CurrentUser, session: SessionDep) -> list[Secret]:
    return list(
        (
            await session.execute(
                select(Secret).where(Secret.owner_id == user.id).order_by(Secret.name)
            )
        ).scalars()
    )


def _encrypt(value: str) -> bytes:
    try:
        return encrypt(value)
    except VaultUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None


@router.post("/secrets", response_model=SecretOut, status_code=201)
async def create_secret(
    body: SecretCreate, request: Request, user: CurrentUser, session: SessionDep
) -> Secret:
    secret = Secret(
        owner_id=user.id,
        name=body.name,
        kind=body.kind,
        description=body.description,
        ciphertext=_encrypt(body.value),
    )
    session.add(secret)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=409, detail="A secret with that name exists") from None
    audit(
        session,
        action="secret.created",
        user_id=user.id,
        request=request,
        target_type="secret",
        target_id=body.name,
    )
    await session.commit()
    await session.refresh(secret)
    return secret


async def _owned_secret(session, user, secret_id: uuid.UUID) -> Secret:
    secret = await session.get(Secret, secret_id)
    if secret is None or secret.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Secret not found")
    return secret


@router.put("/secrets/{secret_id}", response_model=SecretOut)
async def rotate_secret(
    secret_id: uuid.UUID,
    body: SecretUpdate,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
) -> Secret:
    secret = await _owned_secret(session, user, secret_id)
    secret.ciphertext = _encrypt(body.value)
    audit(
        session,
        action="secret.rotated",
        user_id=user.id,
        request=request,
        target_type="secret",
        target_id=secret.name,
    )
    await session.commit()
    await session.refresh(secret)
    return secret


@router.delete("/secrets/{secret_id}", status_code=204)
async def delete_secret(
    secret_id: uuid.UUID, request: Request, user: CurrentUser, session: SessionDep
) -> None:
    secret = await _owned_secret(session, user, secret_id)
    audit(
        session,
        action="secret.deleted",
        user_id=user.id,
        request=request,
        target_type="secret",
        target_id=secret.name,
    )
    await session.delete(secret)
    await session.commit()


@router.get("/tools", response_model=list[ToolOut])
async def list_tools(_: CurrentUser) -> list[dict]:
    return [t.describe() for t in get_registry().all()]


@router.get("/tool-calls", response_model=list[ToolCallOut])
async def list_tool_calls(
    user: CurrentUser,
    session: SessionDep,
    run_id: uuid.UUID | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[ToolCall]:
    stmt = select(ToolCall).where(ToolCall.user_id == user.id)
    if run_id:
        stmt = stmt.where(ToolCall.run_id == run_id)
    return list(
        (await session.execute(stmt.order_by(ToolCall.created_at.desc()).limit(limit))).scalars()
    )
