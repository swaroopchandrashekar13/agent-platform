"""Phase 3 cost tracking, budget alerts, routing preferences, circuit breaker, live feed."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app.api.routes.costs import forecast
from app.control.alerts import check_budget_alerts
from app.control.settings import get_or_create_settings
from app.gateway.base import ChatMessage
from app.gateway.gateway import CircuitBreaker, GatewayError, GatewayRequest
from app.main import app
from app.models import BudgetPolicy, Notification, User
from tests.conftest import FakeAnthropicClient, FakeOllama, build_gateway


async def make_user(sessionmaker, **policy) -> uuid.UUID:
    async with sessionmaker() as s, s.begin():
        user = User(email=f"{uuid.uuid4().hex[:8]}@example.com", hashed_password="x")
        s.add(user)
        await s.flush()
        s.add(BudgetPolicy(user_id=user.id, **policy))
        return user.id


def req(user_id, model="auto", task_type="general", max_tokens=500):
    return GatewayRequest(
        user_id=user_id,
        system="sys",
        messages=[ChatMessage("user", "<task_input>\nHello there.\n</task_input>")],
        model=model,
        task_type=task_type,
        max_tokens=max_tokens,
    )


async def notifications(sessionmaker, user_id) -> list[Notification]:
    async with sessionmaker() as s:
        rows = await s.execute(select(Notification).where(Notification.user_id == user_id))
        return list(rows.scalars())


# ---------- budget alerts ----------


async def test_budget_alerts_fire_once_per_threshold(sessionmaker):
    user = await make_user(sessionmaker, paid_calls_enabled=True, daily_limit_usd=Decimal("0.0040"))
    fake = FakeAnthropicClient(input_tokens=10_000, output_tokens=2_000)  # $0.002 per call
    gw = build_gateway(sessionmaker, anthropic_client=fake, paid_global=True)

    await gw.complete(req(user, model="anthropic/claude-haiku-5-5", max_tokens=100))
    kinds = [(n.kind, n.data.get("threshold")) for n in await notifications(sessionmaker, user)]
    assert ("budget_alert", 50) in kinds and ("budget_alert", 80) not in kinds

    await gw.complete(req(user, model="anthropic/claude-haiku-5-5", max_tokens=100))
    alerts = [n for n in await notifications(sessionmaker, user) if n.kind == "budget_alert"]
    daily = sorted(n.data["threshold"] for n in alerts if n.data["period"] == "daily")
    assert daily == [50, 80, 100]  # each threshold once, never repeated
    assert any(n.severity == "critical" for n in alerts)

    async with sessionmaker() as s:
        assert await check_budget_alerts(s, user) == []  # already raised, nothing new
        await s.commit()

    # The next call is blocked before it's made, and the user is told.
    with pytest.raises(GatewayError) as err:
        await gw.complete(req(user, model="anthropic/claude-haiku-5-5", max_tokens=100))
    assert err.value.budget_blocked
    assert len(fake.calls) == 2
    assert any(n.kind == "budget_blocked" for n in await notifications(sessionmaker, user))


async def test_custom_alert_thresholds(sessionmaker):
    user = await make_user(sessionmaker, paid_calls_enabled=True, daily_limit_usd=Decimal("0.0100"))
    async with sessionmaker() as s:
        settings = await get_or_create_settings(s, user)
        settings.alert_thresholds = [10]
        await s.commit()
    gw = build_gateway(
        sessionmaker,
        anthropic_client=FakeAnthropicClient(input_tokens=10_000, output_tokens=2_000),
        paid_global=True,
    )
    await gw.complete(req(user, model="anthropic/claude-haiku-5-5", max_tokens=100))
    alerts = [n for n in await notifications(sessionmaker, user) if n.kind == "budget_alert"]
    assert [n.data["threshold"] for n in alerts if n.data["period"] == "daily"] == [10]


# ---------- routing ----------


async def test_local_only_and_blocked_models(sessionmaker):
    user = await make_user(sessionmaker, paid_calls_enabled=True)
    fake = FakeAnthropicClient()
    gw = build_gateway(
        sessionmaker, ollama=FakeOllama(reachable=False), anthropic_client=fake, paid_global=True
    )
    async with sessionmaker() as s:
        settings = await get_or_create_settings(s, user)
        settings.local_only = True
        await s.commit()

    result = await gw.complete(req(user))
    assert result.is_demo  # with Ollama down and paid models excluded, only the demo is left
    assert fake.calls == []
    with pytest.raises(GatewayError, match="local-only"):
        await gw.complete(req(user, model="anthropic/claude-haiku-5-5"))

    async with sessionmaker() as s:
        settings = await get_or_create_settings(s, user)
        settings.local_only = False
        settings.blocked_models = ["anthropic/claude-haiku-5-5"]
        await s.commit()
    with pytest.raises(GatewayError, match="blocked"):
        await gw.complete(req(user, model="anthropic/claude-haiku-5-5"))


async def test_preferred_model_goes_first(sessionmaker):
    user = await make_user(sessionmaker)
    gw = build_gateway(sessionmaker)
    async with sessionmaker() as s:
        settings = await get_or_create_settings(s, user)
        settings.preferred_models = {"summarization": "ollama/llama3.1:8b"}
        await s.commit()
    result = await gw.complete(req(user, task_type="summarization"))
    assert result.model == "ollama/llama3.1:8b"


async def test_routing_preview_and_settings_api(client, auth):
    r = await client.get("/api/routing/preview?task_type=summarization", headers=auth)
    assert r.status_code == 200, r.text
    preview = r.json()
    models = [c["model"] for c in preview["candidates"]]
    assert models[0] == "ollama/llama3.2" and models[-1] == "demo/offline"
    paid = [c for c in preview["candidates"] if c["is_paid"]]
    assert paid and all(not c["usable_now"] for c in paid)  # paid calls are off by default

    r = await client.put(
        "/api/settings/controls",
        headers=auth,
        json={"local_only": True, "preferred_models": {"summarization": "ollama/llama3.1:8b"}},
    )
    assert r.status_code == 200, r.text
    preview = (
        await client.get("/api/routing/preview?task_type=summarization", headers=auth)
    ).json()
    assert preview["preferred"] == "ollama/llama3.1:8b"
    assert preview["candidates"][0]["model"] == "ollama/llama3.1:8b"
    assert all(not c["is_paid"] for c in preview["candidates"])
    assert any("local" in e["reason"] for e in preview["excluded"])

    for bad in (
        {"blocked_models": ["nope/model"]},
        {"blocked_providers": ["acme"]},
        {"preferred_models": {"poetry": "ollama/llama3.2"}},
        {"alert_thresholds": [0]},
    ):
        assert (
            await client.put("/api/settings/controls", headers=auth, json=bad)
        ).status_code == 422
    actions = {a["action"] for a in (await client.get("/api/audit", headers=auth)).json()}
    assert "settings.controls_updated" in actions


async def test_circuit_breaker_skips_a_failing_model(sessionmaker):
    user = await make_user(sessionmaker)
    clock = [0.0]
    gw = build_gateway(sessionmaker, ollama=FakeOllama(reachable=False))
    gw.breaker = CircuitBreaker(threshold=2, cooldown_seconds=30, clock=lambda: clock[0])
    for _ in range(2):
        result = await gw.complete(req(user))
        assert {a.model: a.outcome for a in result.attempts}["ollama/llama3.2"] == "provider_error"
    result = await gw.complete(req(user))
    attempt = next(a for a in result.attempts if a.model == "ollama/llama3.2")
    assert attempt.outcome == "skipped" and "circuit" in attempt.detail
    assert gw.breaker.snapshot()["ollama/llama3.2"]["open"]

    clock[0] = 31  # after the cool-down the model is tried again
    result = await gw.complete(req(user))
    assert {a.model: a.outcome for a in result.attempts}["ollama/llama3.2"] == "provider_error"


# ---------- cost overview ----------


def test_forecast_projects_month_end():
    now = datetime(2026, 6, 11, 12, tzinfo=UTC)  # 10.5 days into a 30-day month
    f = forecast(
        now=now,
        today=Decimal("0.10"),
        month=Decimal("1.00"),
        last7=Decimal("0.70"),
        daily_limit=Decimal("1"),
        monthly_limit=Decimal("2"),
    )
    assert f.avg_daily_last_7_usd == Decimal("0.100000")
    assert f.projected_month_usd == Decimal("2.950000")
    assert f.status == "at_risk" and f.days_until_monthly_limit == 10.0

    idle = forecast(
        now=now,
        today=Decimal(0),
        month=Decimal(0),
        last7=Decimal(0),
        daily_limit=Decimal(1),
        monthly_limit=Decimal(10),
    )
    assert idle.status == "no_spend"


async def test_cost_overview_groups_real_usage(client, auth, sessionmaker, fake_ollama):
    agent = (await client.post("/api/agent-templates/research-brief/install", headers=auth)).json()
    r = await client.post(
        f"/api/agents/{agent['id']}/run", headers=auth, json={"input": "Summarise RAG trade-offs."}
    )
    assert r.status_code == 200, r.text

    overview = (await client.get("/api/costs/overview?days=7", headers=auth)).json()
    assert overview["total_calls"] == 1 and overview["free_calls"] == 1
    assert overview["prompt_tokens"] == 120
    assert Decimal(overview["total_cost_usd"]) == 0
    [model] = [m["key"] for m in overview["by_model"]]
    assert model.startswith("ollama/")
    assert [a["label"] for a in overview["by_agent"]] == [agent["name"]]
    assert overview["forecast"]["status"] == "no_spend"
    assert len(overview["by_day"]) == 7

    stats = (await client.get("/api/models/stats", headers=auth)).json()
    llama = next(s for s in stats if s["model"] == model)
    assert llama["calls"] == 1 and llama["failures"] == 0 and not llama["circuit_open"]

    other_headers = await _other_user(client)
    other = (await client.get("/api/costs/overview", headers=other_headers)).json()
    assert other["total_calls"] == 0


async def _other_user(client) -> dict:
    from tests.conftest import register_and_login

    headers, _ = await register_and_login(client, email="else@example.com")
    return headers


# ---------- live feed ----------


def test_live_feed_requires_a_token_and_streams_runs(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "live_poll_seconds", 0.05)
    with TestClient(app) as tc:
        app.state.limiter.reset()
        with tc.websocket_connect("/api/live") as ws:
            ws.send_json({"type": "auth", "token": "not-a-token"})
            closed = ws.receive()
            assert closed["type"] == "websocket.close" and closed["code"] == 4401

        tc.post(
            "/api/auth/register", json={"email": "live@example.com", "password": "pw-1234567890"}
        )
        token = tc.post(
            "/api/auth/login", json={"email": "live@example.com", "password": "pw-1234567890"}
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        agent = tc.post("/api/agent-templates/research-brief/install", headers=headers).json()
        wf = tc.post(
            "/api/workflows",
            headers=headers,
            json={
                "name": "Live",
                "definition": {"steps": [{"key": "a", "title": "A", "agent_id": agent["id"]}]},
            },
        ).json()

        with tc.websocket_connect("/api/live") as ws:
            ws.send_json({"type": "auth", "token": token})
            ready = ws.receive_json()
            assert ready["type"] == "ready"
            run = tc.post(
                f"/api/workflows/{wf['id']}/runs", headers=headers, json={"objective": "Go"}
            ).json()
            seen_run = seen_event = False
            for _ in range(40):
                msg = ws.receive_json()
                if msg["type"] == "runs" and any(r["id"] == run["id"] for r in msg["runs"]):
                    seen_run = True
                if msg["type"] == "events" and any(e["run_id"] == run["id"] for e in msg["events"]):
                    seen_event = True
                if seen_run and seen_event:
                    break
            assert seen_run and seen_event
