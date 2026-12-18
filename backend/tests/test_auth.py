from __future__ import annotations

import jwt

from tests.conftest import register_and_login


async def test_first_user_is_admin_and_second_is_member(client):
    headers, _ = await register_and_login(client, "first@example.com")
    me = (await client.get("/api/auth/me", headers=headers)).json()
    assert me["role"] == "admin"
    headers2, _ = await register_and_login(client, "second@example.com")
    me2 = (await client.get("/api/auth/me", headers=headers2)).json()
    assert me2["role"] == "member"
    assert "hashed_password" not in me2


async def test_duplicate_email_rejected_case_insensitively(client):
    await register_and_login(client, "dup@example.com")
    r = await client.post(
        "/api/auth/register", json={"email": "DUP@example.com", "password": "another-long-pass"}
    )
    assert r.status_code == 409


async def test_weak_password_rejected(client):
    r = await client.post(
        "/api/auth/register", json={"email": "a@example.com", "password": "short"}
    )
    assert r.status_code == 422


async def test_wrong_password_and_unknown_user_give_same_error(client):
    await register_and_login(client, "x@example.com")
    bad = await client.post(
        "/api/auth/login", json={"email": "x@example.com", "password": "wrong-password"}
    )
    unknown = await client.post(
        "/api/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"}
    )
    assert bad.status_code == unknown.status_code == 401
    assert bad.json() == unknown.json()


async def test_protected_routes_need_a_valid_token(client):
    assert (await client.get("/api/agents")).status_code == 401
    assert (
        await client.get("/api/agents", headers={"Authorization": "Bearer junk"})
    ).status_code == 401
    forged = jwt.encode(
        {"sub": "00000000-0000-0000-0000-000000000000", "typ": "access"},
        "some-other-secret-that-is-long-enough-for-hs256",
        algorithm="HS256",
    )
    r = await client.get("/api/agents", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


async def test_expired_token_rejected(client, auth):
    from datetime import UTC, datetime, timedelta

    from app.core.config import get_settings

    me = (await client.get("/api/auth/me", headers=auth)).json()
    past = datetime.now(UTC) - timedelta(hours=2)
    token = jwt.encode(
        {"sub": me["id"], "typ": "access", "iat": past, "exp": past + timedelta(minutes=5)},
        get_settings().resolved_jwt_secret(),
        algorithm="HS256",
    )
    r = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401
