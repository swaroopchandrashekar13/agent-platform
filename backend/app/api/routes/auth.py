from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, SessionDep
from app.core.config import get_settings
from app.core.security import create_access_token, hash_password, verify_password
from app.gateway.budget import get_or_create_policy
from app.models import User, UserRole
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])

# A real hash so failed logins for unknown emails take as long as wrong passwords.
_DUMMY_HASH = hash_password("timing-equaliser-not-a-real-password")


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, session: SessionDep) -> User:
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
    await session.commit()
    await session.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, session: SessionDep) -> TokenResponse:
    user = (
        await session.execute(select(User).where(User.email == body.email.lower()))
    ).scalar_one_or_none()
    ok = verify_password(body.password, user.hashed_password if user else _DUMMY_HASH)
    if user is None or not ok or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token, expires_in = create_access_token(user.id, user.role.value)
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> User:
    return user
