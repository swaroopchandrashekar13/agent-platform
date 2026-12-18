from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Cookie, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, SessionDep
from app.core.config import get_settings
from app.core.security import create_access_token, hash_password, verify_password
from app.gateway.budget import get_or_create_policy
from app.models import RefreshToken, User, UserRole
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserOut
from app.schemas.control import SessionOut
from app.security import sessions
from app.security.audit import audit

router = APIRouter(prefix="/auth", tags=["auth"])

# A real hash so failed logins for unknown emails take as long as wrong passwords.
_DUMMY_HASH = hash_password("timing-equaliser-not-a-real-password")
_FAILURE_WINDOW = 15 * 60


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, request: Request, session: SessionDep) -> User:
    if not get_settings().allow_registration:
        raise HTTPException(status_code=403, detail="Registration is disabled")
    email = body.email.lower()
    user_count = (await session.execute(select(func.count(User.id)))).scalar_one()
    user = User(
        email=email,
        full_name=body.full_name,
        hashed_password=hash_password(body.password),
        # The first account on a fresh install becomes the admin.
        role=UserRole.admin if user_count == 0 else UserRole.member,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Email already registered") from None
    await get_or_create_policy(session, user.id)
    audit(session, action="auth.registered", user_id=user.id, request=request)
    await session.commit()
    await session.refresh(user)
    return user


def _tokens(user: User) -> TokenResponse:
    token, expires_in = create_access_token(user.id, user.role.value)
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest, request: Request, response: Response, session: SessionDep
) -> TokenResponse:
    email = body.email.lower()
    limiter = request.app.state.limiter
    failures_key = f"login-failures:{email}"
    limit = get_settings().login_failures_per_15_minutes
    if limiter.count(failures_key, _FAILURE_WINDOW) >= limit:
        audit(
            session,
            action="auth.login_locked",
            user_id=None,
            request=request,
            outcome="denied",
            detail={"email": email},
        )
        await session.commit()
        raise HTTPException(
            status_code=429,
            detail="Too many failed sign-ins for this account. Try again in 15 minutes.",
            headers={"Retry-After": str(_FAILURE_WINDOW)},
        )
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    ok = verify_password(body.password, user.hashed_password if user else _DUMMY_HASH)
    if user is None or not ok or not user.is_active:
        limiter.hit(failures_key, 10_000, _FAILURE_WINDOW)
        audit(
            session,
            action="auth.login_failed",
            user_id=user.id if user else None,
            request=request,
            outcome="denied",
            detail={"email": email},
        )
        await session.commit()
        raise HTTPException(status_code=401, detail="Invalid email or password")
    issued = await sessions.issue(session, user, request)
    audit(
        session,
        action="auth.login",
        user_id=user.id,
        request=request,
        target_type="session",
        target_id=issued.record.family_id,
    )
    await session.commit()
    sessions.set_cookie(response, issued.token)
    return _tokens(user)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    response: Response,
    session: SessionDep,
    tf_refresh: str | None = Cookie(default=None),
) -> TokenResponse:
    if not tf_refresh:
        raise HTTPException(status_code=401, detail="Not signed in")
    try:
        user, issued = await sessions.rotate(session, tf_refresh, request)
    except sessions.SessionError as exc:
        sessions.clear_cookie(response)
        raise HTTPException(
            status_code=401, detail=str(exc), headers={"set-cookie": _cleared_cookie()}
        ) from None
    await session.commit()
    sessions.set_cookie(response, issued.token)
    return _tokens(user)


def _cleared_cookie() -> str:
    # HTTPException responses don't carry the response object's cookies, so build the header.
    secure = "; Secure" if get_settings().secure_cookies else ""
    return (
        f"{sessions.COOKIE_NAME}=; Max-Age=0; Path={sessions.COOKIE_PATH}; HttpOnly; "
        f"SameSite=strict{secure}"
    )


@router.post("/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    session: SessionDep,
    tf_refresh: str | None = Cookie(default=None),
) -> None:
    if tf_refresh:
        record = await sessions.end(session, tf_refresh)
        if record is not None:
            audit(
                session,
                action="auth.logout",
                user_id=record.user_id,
                request=request,
                target_type="session",
                target_id=record.family_id,
            )
        await session.commit()
    sessions.clear_cookie(response)


@router.post("/logout-all", status_code=204)
async def logout_all(
    request: Request, response: Response, user: CurrentUser, session: SessionDep
) -> None:
    await sessions.revoke_all(session, user.id, "logout_all")
    audit(session, action="auth.logout_all", user_id=user.id, request=request)
    await session.commit()
    sessions.clear_cookie(response)


@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(
    user: CurrentUser, session: SessionDep, tf_refresh: str | None = Cookie(default=None)
) -> list[SessionOut]:
    now = datetime.now(UTC)
    rows = (
        await session.execute(
            select(RefreshToken).where(
                RefreshToken.user_id == user.id,
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > now,
            )
        )
    ).scalars()
    current_hash = sessions._hash(tf_refresh) if tf_refresh else None
    families: dict[uuid.UUID, list[RefreshToken]] = {}
    for r in rows:
        families.setdefault(r.family_id, []).append(r)
    out = []
    for family_id, tokens in families.items():
        first = (
            await session.execute(
                select(func.min(RefreshToken.created_at)).where(RefreshToken.family_id == family_id)
            )
        ).scalar_one()
        latest = max(tokens, key=lambda t: t.created_at)
        out.append(
            SessionOut(
                family_id=family_id,
                started_at=first,
                last_used_at=latest.created_at,
                expires_at=latest.expires_at,
                ip=latest.ip,
                user_agent=latest.user_agent,
                current=any(t.token_hash == current_hash for t in tokens),
            )
        )
    return sorted(out, key=lambda s: s.last_used_at or s.started_at, reverse=True)


@router.delete("/sessions/{family_id}", status_code=204)
async def end_session(
    family_id: uuid.UUID, request: Request, user: CurrentUser, session: SessionDep
) -> None:
    owned = (
        await session.execute(
            select(func.count(RefreshToken.id)).where(
                RefreshToken.family_id == family_id, RefreshToken.user_id == user.id
            )
        )
    ).scalar_one()
    if not owned:
        raise HTTPException(status_code=404, detail="Session not found")
    await sessions.revoke_family(session, family_id, "ended_by_user")
    audit(
        session,
        action="auth.session_ended",
        user_id=user.id,
        request=request,
        target_type="session",
        target_id=family_id,
    )
    await session.commit()


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> User:
    return user
