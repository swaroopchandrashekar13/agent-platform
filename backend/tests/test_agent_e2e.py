"""End to end through the HTTP API: install the Research Brief Agent, run it, inspect results."""

from __future__ import annotations

from app.agents.runtime import AgentRuntime
from app.main import app
from tests.conftest import FakeAnthropicClient, FakeOllama, build_gateway

TOPIC = "Compare retrieval-augmented generation with fine-tuning for a small support team."


async def install(client, auth):
    r = await client.post("/api/agent-templates/research-brief/install", headers=auth)
    assert r.status_code == 201
    return r.json()


async def test_research_agent_runs_end_to_end_on_local_model(client, auth, fake_ollama):
    agent = await install(client, auth)
    r = await client.post(f"/api/agents/{agent['id']}/run", json={"input": TOPIC}, headers=auth)
    assert r.status_code == 200, r.text
    ex = r.json()
    assert ex["status"] == "succeeded"
    assert ex["model_used"] == "ollama/llama3.1:8b"  # research -> medium tier, free first
    assert ex["is_demo_output"] is False
    assert ex["output"].startswith("## Summary")
    assert (ex["prompt_tokens"], ex["completion_tokens"], float(ex["cost_usd"])) == (120, 45, 0.0)
    assert ex["started_at"] and ex["completed_at"] and ex["iterations"] == 1

    # What the model actually received: platform policy + agent prompt, wrapped input.
    sent = fake_ollama.requests[-1]
    assert sent["messages"][0]["role"] == "system"
    assert "Platform policy" in sent["messages"][0]["content"]
    assert "Research Brief Agent" in sent["messages"][0]["content"]
    assert sent["messages"][1]["content"].startswith("<task_input>")
    assert sent["options"]["num_predict"] == 2048  # from the default budget policy

    history = (await client.get(f"/api/executions?agent_id={agent['id']}", headers=auth)).json()
    assert [h["id"] for h in history] == [ex["id"]]
    assert (await client.get(f"/api/executions/{ex['id']}", headers=auth)).json()[
        "status"
    ] == "succeeded"

    usage = (await client.get("/api/usage/summary", headers=auth)).json()
    assert usage["total_calls"] == 1 and usage["by_agent"][0]["key"] == "Research Brief Agent"
    assert usage["by_model"][0]["key"] == "ollama/llama3.1:8b"

    overview = (await client.get("/api/overview", headers=auth)).json()
    assert overview["agents_total"] == 1 and overview["executions"]["succeeded"] == 1


async def test_demo_fallback_is_labelled(client, auth, sessionmaker):
    gw = build_gateway(sessionmaker, ollama=FakeOllama(reachable=False))
    app.state.gateway, app.state.runtime = gw, AgentRuntime(gw)
    agent = await install(client, auth)
    ex = (
        await client.post(f"/api/agents/{agent['id']}/run", json={"input": TOPIC}, headers=auth)
    ).json()
    assert ex["status"] == "succeeded" and ex["is_demo_output"] is True
    assert ex["output"].startswith("[DEMO OUTPUT")
    assert any(a["outcome"] == "provider_error" for a in ex["gateway_trace"])


async def test_budget_block_pauses_execution(client, auth, sessionmaker):
    gw = build_gateway(
        sessionmaker,
        ollama=FakeOllama(reachable=False),
        demo=False,
        anthropic_client=FakeAnthropicClient(),
    )
    app.state.gateway, app.state.runtime = gw, AgentRuntime(gw)
    agent = (
        await client.post(
            "/api/agents",
            headers=auth,
            json={
                "name": "Paid only",
                "role": "r",
                "system_prompt": "p",
                "model": "anthropic/claude-haiku-5-5",
            },
        )
    ).json()
    ex = (
        await client.post(f"/api/agents/{agent['id']}/run", json={"input": "x"}, headers=auth)
    ).json()
    assert ex["status"] == "paused_budget"
    assert "Paid model calls are disabled" in ex["error"]


async def test_failed_execution_is_recorded(client, auth, sessionmaker):
    gw = build_gateway(sessionmaker, ollama=FakeOllama(reachable=False), demo=False)
    app.state.gateway, app.state.runtime = gw, AgentRuntime(gw)
    agent = (
        await client.post(
            "/api/agents",
            headers=auth,
            json={
                "name": "Local only",
                "role": "r",
                "system_prompt": "p",
                "model": "ollama/llama3.2",
            },
        )
    ).json()
    ex = (
        await client.post(f"/api/agents/{agent['id']}/run", json={"input": "x"}, headers=auth)
    ).json()
    assert ex["status"] == "failed" and "Ollama unreachable" in ex["error"]
    overview = (await client.get("/api/overview", headers=auth)).json()
    assert overview["executions"]["failed"] == 1


async def test_budget_and_models_endpoints(client, auth):
    budget = (await client.get("/api/budget", headers=auth)).json()
    assert budget["policy"]["paid_calls_enabled"] is False
    assert budget["paid_calls_enabled_globally"] is False
    r = await client.put(
        "/api/budget",
        headers=auth,
        json={
            "daily_limit_usd": "0.25",
            "provider_monthly_limits": {"anthropic": "1.5"},
        },
    )
    assert r.status_code == 200
    assert float(r.json()["policy"]["daily_limit_usd"]) == 0.25
    assert r.json()["policy"]["provider_monthly_limits"] == {"anthropic": "1.5"}
    assert (
        await client.put("/api/budget", headers=auth, json={"daily_limit_usd": "-1"})
    ).status_code == 422

    models = {m["id"]: m for m in (await client.get("/api/models", headers=auth)).json()}
    assert models["ollama/llama3.2"]["usable_now"] is True
    assert models["anthropic/claude-opus-5-5"]["usable_now"] is False
    assert models["anthropic/claude-opus-5-5"]["is_paid"] is True


async def test_health(client):
    assert (await client.get("/api/health")).json() == {"status": "ok", "database": "ok"}
