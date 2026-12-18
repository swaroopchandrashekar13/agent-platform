"""Model gateway + budget guard: routing, fallback and hard spending limits."""

from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.gateway.base import ChatMessage
from app.gateway.gateway import GatewayError, GatewayRequest
from app.gateway.registry import ModelCatalog
from app.gateway.router import route
from app.models import BudgetPolicy, UsageRecord, UsageStatus, User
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


async def usage_rows(sessionmaker, user_id):
    async with sessionmaker() as s:
        rows = await s.execute(select(UsageRecord).where(UsageRecord.user_id == user_id))
        return list(rows.scalars())


def test_auto_routing_prefers_free_models_and_never_escalates_paid_tier():
    catalog = ModelCatalog.load()
    order = [s.id for s in route(catalog, "summarization", include_demo=True)]
    assert order[0] == "ollama/llama3.2"
    assert order[-1] == "demo/offline"
    first_paid = next(i for i, m in enumerate(order) if m.startswith("anthropic/"))
    assert all(not m.startswith("anthropic/") for m in order[:first_paid])
    # A small task never auto-routes to a paid medium/large model.
    assert "anthropic/claude-opus-5-5" not in order
    assert "anthropic/claude-sonnet-5-5" not in order
    code = [s.id for s in route(catalog, "code", include_demo=False)]
    assert code[0] == "ollama/qwen2.5-coder:7b"
    assert "anthropic/claude-opus-5-5" not in code


async def test_free_local_call_is_recorded_with_zero_cost(sessionmaker):
    user = await make_user(sessionmaker)
    gw = build_gateway(sessionmaker)
    result = await gw.complete(req(user, task_type="summarization"))
    assert result.model == "ollama/llama3.2" and not result.is_demo
    assert (result.prompt_tokens, result.completion_tokens, result.cost_usd) == (120, 45, 0)
    [row] = await usage_rows(sessionmaker, user)
    assert row.status == UsageStatus.settled and row.cost_usd == 0 and row.latency_ms is not None


async def test_unreachable_ollama_falls_back_to_labelled_demo(sessionmaker):
    user = await make_user(sessionmaker)
    gw = build_gateway(sessionmaker, ollama=FakeOllama(reachable=False))
    result = await gw.complete(req(user))
    assert result.is_demo and result.text.startswith("[DEMO OUTPUT")
    outcomes = {a.model: a.outcome for a in result.attempts}
    assert outcomes["ollama/llama3.2"] == "provider_error"
    # Once Ollama is known to be down, its other models are skipped, not retried.
    assert outcomes["ollama/llama3.1:8b"] == "skipped"
    assert "<task_input>" not in result.text
    assert outcomes["anthropic/claude-haiku-5-5"] == "not_configured"
    # Failed reservations are released, not charged.
    failed = [r for r in await usage_rows(sessionmaker, user) if r.status == UsageStatus.failed]
    assert failed and all(r.cost_usd == 0 for r in failed)


async def test_explicit_model_never_silently_switches(sessionmaker):
    user = await make_user(sessionmaker)
    gw = build_gateway(sessionmaker, ollama=FakeOllama(reachable=False))
    with pytest.raises(GatewayError) as err:
        await gw.complete(req(user, model="ollama/llama3.1:8b"))
    assert [a.model for a in err.value.attempts] == ["ollama/llama3.1:8b"]


@pytest.mark.parametrize(
    "paid_global,paid_user,code_word",
    [
        (False, True, "deployment"),
        (True, False, "budget settings"),
    ],
)
async def test_paid_calls_blocked_unless_both_switches_on(
    sessionmaker, paid_global, paid_user, code_word
):
    user = await make_user(sessionmaker, paid_calls_enabled=paid_user)
    fake = FakeAnthropicClient()
    gw = build_gateway(sessionmaker, anthropic_client=fake, paid_global=paid_global)
    with pytest.raises(GatewayError) as err:
        await gw.complete(req(user, model="anthropic/claude-haiku-5-5"))
    assert err.value.budget_blocked
    assert code_word in err.value.attempts[0].detail
    assert fake.calls == []  # the provider was never contacted
    assert await usage_rows(sessionmaker, user) == []


async def test_fallback_cannot_bypass_budget(sessionmaker):
    """Ollama down, paid disabled: auto-routing must end on the free demo, never on paid."""
    user = await make_user(sessionmaker)
    fake = FakeAnthropicClient()
    gw = build_gateway(sessionmaker, ollama=FakeOllama(reachable=False), anthropic_client=fake)
    result = await gw.complete(req(user))
    assert result.provider == "demo" and fake.calls == []
    denied = [a for a in result.attempts if a.outcome == "budget_denied"]
    assert denied and all(a.provider == "anthropic" for a in denied)


async def test_paid_call_costs_are_computed_and_settled(sessionmaker):
    user = await make_user(sessionmaker, paid_calls_enabled=True)
    fake = FakeAnthropicClient(input_tokens=10_000, output_tokens=2_000)
    gw = build_gateway(sessionmaker, anthropic_client=fake, paid_global=True)
    result = await gw.complete(req(user, model="anthropic/claude-haiku-5-5", max_tokens=4000))
    # Haiku 5.5: $0.10 / $0.50 per million tokens.
    assert result.cost_usd == Decimal("0.002000")
    assert fake.calls[0]["model"] == "claude-haiku-5-5"
    assert fake.calls[0]["max_tokens"] == 4000
    [row] = await usage_rows(sessionmaker, user)
    assert row.status == UsageStatus.settled and row.cost_usd == Decimal("0.002000")


async def test_daily_limit_blocks_paid_call_before_it_is_made(sessionmaker):
    user = await make_user(sessionmaker, paid_calls_enabled=True, daily_limit_usd=Decimal("0.001"))
    fake = FakeAnthropicClient()
    gw = build_gateway(sessionmaker, anthropic_client=fake, paid_global=True)
    # Reservation = estimate with max_tokens output: 20k tokens of Opus output = $0.40.
    with pytest.raises(GatewayError) as err:
        await gw.complete(req(user, model="anthropic/claude-opus-5-5", max_tokens=20_000))
    assert err.value.budget_blocked and "Daily budget" in err.value.attempts[0].detail
    assert fake.calls == []


async def test_provider_and_model_limits(sessionmaker):
    user = await make_user(
        sessionmaker,
        paid_calls_enabled=True,
        provider_monthly_limits={"anthropic": "0.0001"},
    )
    gw = build_gateway(sessionmaker, anthropic_client=FakeAnthropicClient(), paid_global=True)
    with pytest.raises(GatewayError) as err:
        await gw.complete(req(user, model="anthropic/claude-haiku-5-5", max_tokens=1000))
    assert "Provider 'anthropic'" in err.value.attempts[0].detail

    user2 = await make_user(
        sessionmaker,
        paid_calls_enabled=True,
        model_monthly_limits={"anthropic/claude-haiku-5-5": "0.0001"},
    )
    with pytest.raises(GatewayError) as err:
        await gw.complete(req(user2, model="anthropic/claude-haiku-5-5", max_tokens=1000))
    assert "Model 'anthropic/claude-haiku-5-5'" in err.value.attempts[0].detail


async def test_concurrent_reservations_cannot_overspend(sessionmaker):
    """Each call reserves $0.0050; the limit allows exactly two of five concurrent calls."""
    user = await make_user(sessionmaker, paid_calls_enabled=True, daily_limit_usd=Decimal("0.0105"))

    class SlowClient(FakeAnthropicClient):
        def __init__(self):
            super().__init__(input_tokens=1, output_tokens=1)
            inner = self.messages.create

            async def slow_create(**kw):
                await asyncio.sleep(0.2)
                return await inner(**kw)

            self.messages.create = slow_create

    fake = SlowClient()
    gw = build_gateway(sessionmaker, anthropic_client=fake, paid_global=True)
    # 10,000 output tokens on Haiku 5.5 = $0.005 reserved per call.
    results = await asyncio.gather(
        *[
            gw.complete(req(user, model="anthropic/claude-haiku-5-5", max_tokens=10_000))
            for _ in range(5)
        ],
        return_exceptions=True,
    )
    ok = [r for r in results if not isinstance(r, Exception)]
    blocked = [r for r in results if isinstance(r, GatewayError) and r.budget_blocked]
    assert len(ok) == 2 and len(blocked) == 3
    assert len(fake.calls) == 2


async def test_refusal_is_billed_and_reported(sessionmaker):
    user = await make_user(sessionmaker, paid_calls_enabled=True)
    fake = FakeAnthropicClient(input_tokens=1_000_000, output_tokens=0, stop="refusal")
    gw = build_gateway(sessionmaker, anthropic_client=fake, paid_global=True)
    with pytest.raises(GatewayError) as err:
        await gw.complete(req(user, model="anthropic/claude-haiku-5-5"))
    assert "refusal" in err.value.attempts[0].detail
    [row] = await usage_rows(sessionmaker, user)
    assert row.status == UsageStatus.settled and row.cost_usd == Decimal("0.100000")


async def test_unknown_model_rejected(sessionmaker):
    user = await make_user(sessionmaker)
    gw = build_gateway(sessionmaker)
    with pytest.raises(GatewayError):
        await gw.complete(req(user, model="ghost/model"))
