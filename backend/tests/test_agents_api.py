from __future__ import annotations

from tests.conftest import register_and_login

AGENT = {
    "name": "Summariser",
    "role": "Summary specialist",
    "system_prompt": "Summarise the input in three bullet points.",
    "task_type": "summarization",
    "model": "auto",
}


async def test_agent_crud_clone_and_validation(client, auth):
    r = await client.post("/api/agents", json=AGENT, headers=auth)
    assert r.status_code == 201, r.text
    agent = r.json()
    assert agent["status"] == "active" and float(agent["budget_limit_usd"]) == 0.5

    assert (await client.post("/api/agents", json=AGENT, headers=auth)).status_code == 409
    bad_model = {**AGENT, "name": "B", "model": "nope/model"}
    assert (await client.post("/api/agents", json=bad_model, headers=auth)).status_code == 422
    bad_tool = {**AGENT, "name": "C", "tools": ["shell"]}
    assert (await client.post("/api/agents", json=bad_tool, headers=auth)).status_code == 422
    bad_task = {**AGENT, "name": "D", "task_type": "astrology"}
    assert (await client.post("/api/agents", json=bad_task, headers=auth)).status_code == 422

    r = await client.patch(
        f"/api/agents/{agent['id']}",
        json={"system_prompt": "New prompt", "status": "inactive"},
        headers=auth,
    )
    assert r.status_code == 200 and r.json()["system_prompt"] == "New prompt"

    clone = (await client.post(f"/api/agents/{agent['id']}/clone", headers=auth)).json()
    assert clone["name"] == "Summariser (copy)" and clone["system_prompt"] == "New prompt"
    clone2 = (await client.post(f"/api/agents/{agent['id']}/clone", headers=auth)).json()
    assert clone2["name"] == "Summariser (copy) 2"

    assert len((await client.get("/api/agents", headers=auth)).json()) == 3
    assert (await client.delete(f"/api/agents/{clone['id']}", headers=auth)).status_code == 204
    assert len((await client.get("/api/agents", headers=auth)).json()) == 2


async def test_agents_are_private_to_their_owner(client, auth):
    agent = (await client.post("/api/agents", json=AGENT, headers=auth)).json()
    other, _ = await register_and_login(client, "intruder@example.com")
    assert (await client.get(f"/api/agents/{agent['id']}", headers=other)).status_code == 404
    assert (
        await client.patch(f"/api/agents/{agent['id']}", json={"name": "x"}, headers=other)
    ).status_code == 404
    r = await client.post(f"/api/agents/{agent['id']}/run", json={"input": "hi"}, headers=other)
    assert r.status_code == 404
    assert (await client.get("/api/agents", headers=other)).json() == []


async def test_template_install(client, auth):
    templates = (await client.get("/api/agent-templates", headers=auth)).json()
    assert [t["key"] for t in templates][:3] == [
        "research-brief",
        "critical-reviewer",
        "report-writer",
    ]
    assert {"job-scout", "resume-tailor", "academic-scout", "fact-checker"} <= {
        t["key"] for t in templates
    }
    r = await client.post("/api/agent-templates/research-brief/install", headers=auth)
    assert r.status_code == 201
    assert r.json()["template_key"] == "research-brief"
    assert (
        await client.post("/api/agent-templates/missing/install", headers=auth)
    ).status_code == 404


async def test_inactive_agent_cannot_run(client, auth):
    agent = (
        await client.post("/api/agents", json={**AGENT, "status": "inactive"}, headers=auth)
    ).json()
    r = await client.post(f"/api/agents/{agent['id']}/run", json={"input": "hello"}, headers=auth)
    assert r.status_code == 409
