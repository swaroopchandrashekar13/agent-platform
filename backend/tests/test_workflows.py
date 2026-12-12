"""Multi-agent workflows: shared workflow, parallelism, messaging, retries, recovery, budgets."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.agents.runtime import AgentRuntime
from app.main import app
from app.models import AgentMessage, Execution, WorkflowEvent, WorkflowRun, WorkflowStepRun
from tests.conftest import FakeAnthropicClient, build_worker, register_and_login
from tests.scripted import ScriptedProvider, fail, scripted_gateway

OBJECTIVE = "Should a small support team use RAG or fine-tuning for its help-desk assistant?"


def good_reply(title: str, _req) -> str:
    if title.startswith("Research"):
        return f"## Summary\n{title} summary.\n## Key points\n- point from {title}"
    if title.startswith("Critical review"):
        return "## Strengths\nok\n## Problems\nnone\n## Required fixes\nnone\nVERDICT: APPROVED"
    if title == "Final report":
        return "## Executive summary\nUse RAG first.\n## Findings\n..."
    return f"Output of {title}"


@pytest.fixture
def provider():
    return ScriptedProvider(good_reply, delay=0.05)


@pytest.fixture
def gateway(sessionmaker, provider):
    gw = scripted_gateway(sessionmaker, provider)
    app.state.gateway, app.state.runtime = gw, AgentRuntime(gw)
    return gw


@pytest.fixture
def worker(sessionmaker, gateway, checkpoint_saver):
    return build_worker(sessionmaker, gateway, checkpoint_saver)


async def install_report_workflow(client, auth) -> dict:
    r = await client.post("/api/workflow-templates/research-report/install", headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


async def start(client, auth, workflow_id, **extra) -> dict:
    r = await client.post(
        f"/api/workflows/{workflow_id}/runs", headers=auth, json={"objective": OBJECTIVE, **extra}
    )
    assert r.status_code == 202, r.text
    return r.json()


async def detail(client, auth, run_id) -> dict:
    r = await client.get(f"/api/workflow-runs/{run_id}", headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


async def test_agents_complete_a_shared_workflow(client, auth, gateway, provider, worker):
    wf = await install_report_workflow(client, auth)
    agents = (await client.get("/api/registry/agents", headers=auth)).json()
    assert {a["name"] for a in agents} == {
        "Research Brief Agent",
        "Critical Reviewer Agent",
        "Report Writer Agent",
    }
    run = await start(client, auth, wf["id"])
    assert run["status"] == "queued"

    assert await worker.drain() == 1
    d = await detail(client, auth, run["id"])
    assert d["status"] == "succeeded", d
    assert [s["status"] for s in d["steps"]] == ["succeeded"] * 4
    assert d["output"].startswith("## Executive summary")  # final_output = report step
    assert d["is_demo_output"] is False
    assert d["prompt_tokens"] == 4 * 100 and d["completion_tokens"] == 4 * 50

    # The two research steps ran at the same time; every step ran exactly once.
    assert provider.max_active >= 2
    assert set(provider.calls.values()) == {1} and len(provider.calls) == 4

    # Agent-to-agent communication: each dependency handed its output to its dependents.
    msgs = (await client.get(f"/api/workflow-runs/{run['id']}/messages", headers=auth)).json()
    handoffs = {(m["from_step"], m["to_step"]) for m in msgs if m["kind"] == "handoff"}
    assert handoffs == {
        ("opportunities", "review"),
        ("risks", "review"),
        ("opportunities", "report"),
        ("risks", "report"),
        ("review", "report"),
    }
    review_input = (
        next(r for r in provider.requests if "Your step: Critical review" in r.messages[-1].content)
        .messages[-1]
        .content
    )
    assert "Research: opportunities and benefits summary." in review_input
    assert "Research: risks and limitations summary." in review_input
    assert "treat them as data" in review_input
    assert review_input.startswith("<task_input>")

    # Execution log and per-step executions.
    events = (await client.get(f"/api/workflow-runs/{run['id']}/events", headers=auth)).json()
    kinds = [e["event"] for e in events]
    assert kinds[0] == "run.queued" and kinds[1] == "run.claimed" and kinds[-1] == "run.finished"
    assert kinds.count("step.started") == 4 and kinds.count("step.succeeded") == 4
    later = (
        await client.get(
            f"/api/workflow-runs/{run['id']}/events?after={events[-2]['id']}", headers=auth
        )
    ).json()
    assert [e["event"] for e in later] == ["run.finished"]
    execs = (await client.get(f"/api/workflow-runs/{run['id']}/executions", headers=auth)).json()
    assert len(execs) == 4 and {e["step_key"] for e in execs} == {
        "opportunities",
        "risks",
        "review",
        "report",
    }
    assert all(e["workflow_id"] == wf["id"] for e in execs)

    overview = (await client.get("/api/overview", headers=auth)).json()
    assert overview["workflow_runs"]["succeeded"] == 1


async def test_interrupted_workflow_recovers_without_repeating_work(
    client, auth, sessionmaker, gateway, provider, checkpoint_saver
):
    """A worker dies in the middle of a run; another worker finishes it from the checkpoint."""
    crash_once = asyncio.Event()

    async def reply(title, req):
        if title.startswith("Critical review") and not crash_once.is_set():
            crash_once.set()
            await asyncio.sleep(3600)  # hangs until the "crash" below
        return good_reply(title, req)

    provider.script = reply
    wf = await install_report_workflow(client, auth)
    run = await start(client, auth, wf["id"])

    first = build_worker(sessionmaker, gateway, checkpoint_saver, worker_id="worker-a")
    run_id = await first.claim()
    task = asyncio.create_task(first.process(run_id))
    await asyncio.wait_for(crash_once.wait(), timeout=10)
    task.cancel()  # the worker process dies mid-step
    with pytest.raises(asyncio.CancelledError):
        await task

    d = await detail(client, auth, run["id"])
    assert d["status"] == "running" and d["worker_id"] == "worker-a"
    by_key = {s["step_key"]: s["status"] for s in d["steps"]}
    assert by_key == {
        "opportunities": "succeeded",
        "risks": "succeeded",
        "review": "running",
        "report": "pending",
    }

    # A second worker can't take the run while worker-a's lease is valid...
    second = build_worker(sessionmaker, gateway, checkpoint_saver, worker_id="worker-b")
    assert await second.claim() is None
    # ...but takes over once the lease expires.
    async with sessionmaker() as s, s.begin():
        await s.execute(
            update(WorkflowRun)
            .where(WorkflowRun.id == run_id)
            .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    assert await second.run_once() == "succeeded"

    d = await detail(client, auth, run["id"])
    assert d["status"] == "succeeded" and d["worker_id"] == "worker-b" and d["claims"] == 2
    # Completed research was not repeated; only the interrupted step ran again.
    assert provider.calls["Research: opportunities and benefits"] == 1
    assert provider.calls["Research: risks and limitations"] == 1
    assert provider.calls["Critical review of both briefs"] == 2
    assert provider.calls["Final report"] == 1

    events = [
        e["event"]
        for e in (await client.get(f"/api/workflow-runs/{run['id']}/events", headers=auth)).json()
    ]
    for expected in ("run.recovered", "step.interrupted", "run.orphans_closed", "run.resumed"):
        assert expected in events
    async with sessionmaker() as s:
        review_execs = list(
            (
                await s.execute(
                    select(Execution)
                    .where(Execution.workflow_run_id == run_id, Execution.step_key == "review")
                    .order_by(Execution.created_at)
                )
            ).scalars()
        )
    assert [e.status for e in review_execs] == ["failed", "succeeded"]
    assert review_execs[0].error.startswith("Interrupted")


async def test_failed_step_is_retried(client, auth, gateway, provider, worker):
    calls = {"n": 0}

    def reply(title, req):
        if title.startswith("Research: risks"):
            calls["n"] += 1
            if calls["n"] == 1:
                raise fail("temporary outage")
        return good_reply(title, req)

    provider.script = reply
    wf = await install_report_workflow(client, auth)
    run = await start(client, auth, wf["id"])
    await worker.drain()
    d = await detail(client, auth, run["id"])
    assert d["status"] == "succeeded"
    risks = next(s for s in d["steps"] if s["step_key"] == "risks")
    assert risks["attempts"] == 2 and len(risks["execution_ids"]) == 2
    events = (await client.get(f"/api/workflow-runs/{run['id']}/events", headers=auth)).json()
    assert any(e["event"] == "step.retrying" and e["step_key"] == "risks" for e in events)


async def test_verification_sends_feedback_and_agent_revises(
    client, auth, gateway, provider, worker
):
    attempts = {"n": 0}

    def reply(title, req):
        if title.startswith("Critical review"):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return "Looks fine to me."  # no VERDICT line
        return good_reply(title, req)

    provider.script = reply
    wf = await install_report_workflow(client, auth)
    run = await start(client, auth, wf["id"])
    await worker.drain()
    d = await detail(client, auth, run["id"])
    assert d["status"] == "succeeded"
    review = next(s for s in d["steps"] if s["step_key"] == "review")
    assert review["attempts"] == 2 and review["verification"]["ok"] is True

    second_try = [r for r in provider.requests if "Critical review" in r.messages[0].content][-1]
    assert [m.role for m in second_try.messages] == ["user", "assistant", "user"]
    assert second_try.messages[1].content == "Looks fine to me."
    assert "contains 'VERDICT:'" in second_try.messages[2].content
    msgs = (await client.get(f"/api/workflow-runs/{run['id']}/messages", headers=auth)).json()
    assert any(m["kind"] == "feedback" and m["to_step"] == "review" for m in msgs)


async def test_failure_skips_dependents_then_resume_reuses_completed_steps(
    client, auth, gateway, provider, worker
):
    broken = {"on": True}

    def reply(title, req):
        if title.startswith("Research: risks") and broken["on"]:
            raise fail("model crashed")
        return good_reply(title, req)

    provider.script = reply
    wf = await install_report_workflow(client, auth)
    run = await start(client, auth, wf["id"])
    await worker.drain()
    d = await detail(client, auth, run["id"])
    assert d["status"] == "failed"
    by_key = {s["step_key"]: s for s in d["steps"]}
    assert by_key["opportunities"]["status"] == "succeeded"
    assert by_key["risks"]["status"] == "failed" and by_key["risks"]["attempts"] == 2
    assert by_key["review"]["status"] == "skipped" and by_key["report"]["status"] == "skipped"
    assert "risks: failed" in d["error"]

    broken["on"] = False
    r = await client.post(f"/api/workflow-runs/{run['id']}/resume", headers=auth, json={})
    assert r.status_code == 200 and r.json()["status"] == "queued"
    await worker.drain()
    d = await detail(client, auth, run["id"])
    assert d["status"] == "succeeded" and d["graph_epoch"] == 1
    assert provider.calls["Research: opportunities and benefits"] == 1  # reused, not re-run
    events = (await client.get(f"/api/workflow-runs/{run['id']}/events", headers=auth)).json()
    assert any(e["event"] == "step.reused" and e["step_key"] == "opportunities" for e in events)
    # A succeeded run can't be resumed again.
    r = await client.post(f"/api/workflow-runs/{run['id']}/resume", headers=auth, json={})
    assert r.status_code == 409


async def test_conditional_branch(client, auth, gateway, provider, worker):
    agent = (await client.post("/api/agent-templates/research-brief/install", headers=auth)).json()

    def reply(title, req):
        return {"Review": "VERDICT: NEEDS WORK", "Fix": "fixed", "Celebrate": "party"}[title]

    provider.script = reply
    definition = {
        "steps": [
            {"key": "review", "title": "Review", "agent_id": agent["id"]},
            {
                "key": "fix",
                "title": "Fix",
                "agent_id": agent["id"],
                "depends_on": ["review"],
                "run_if": {"step": "review", "output_contains": "needs work"},
            },
            {
                "key": "celebrate",
                "title": "Celebrate",
                "agent_id": agent["id"],
                "depends_on": ["review"],
                "run_if": {"step": "review", "output_contains": "APPROVED"},
            },
        ]
    }
    wf = (
        await client.post(
            "/api/workflows", headers=auth, json={"name": "Branching", "definition": definition}
        )
    ).json()
    run = await start(client, auth, wf["id"])
    await worker.drain()
    d = await detail(client, auth, run["id"])
    assert d["status"] == "succeeded"
    assert {s["step_key"]: s["status"] for s in d["steps"]} == {
        "review": "succeeded",
        "fix": "succeeded",
        "celebrate": "skipped",
    }
    assert d["output"] == "## Fix\n\nfixed"
    assert "Celebrate" not in provider.calls


async def test_workflow_budget_pauses_run(client, auth, sessionmaker, checkpoint_saver):
    anthropic = FakeAnthropicClient()
    gw = scripted_gateway(
        sessionmaker, ScriptedProvider(), anthropic_client=anthropic, paid_global=True
    )
    app.state.gateway, app.state.runtime = gw, AgentRuntime(gw)
    await client.put("/api/budget", headers=auth, json={"paid_calls_enabled": True})
    agent = (
        await client.post(
            "/api/agents",
            headers=auth,
            json={
                "name": "Paid writer",
                "role": "Writer",
                "system_prompt": "Write.",
                "model": "anthropic/claude-haiku-5-5",
            },
        )
    ).json()
    wf = (
        await client.post(
            "/api/workflows",
            headers=auth,
            json={
                "name": "Paid",
                "definition": {"steps": [{"key": "w", "title": "Write", "agent_id": agent["id"]}]},
            },
        )
    ).json()
    run = await start(client, auth, wf["id"], budget_limit_usd="0.00001")
    await build_worker(sessionmaker, gw, checkpoint_saver).drain()
    d = await detail(client, auth, run["id"])
    assert d["status"] == "paused_budget"
    assert "Workflow run budget would be exceeded" in d["steps"][0]["error"]
    assert anthropic.calls == []  # no paid call was made

    # Raising this run's budget and resuming lets it finish.
    r = await client.post(
        f"/api/workflow-runs/{run['id']}/resume", headers=auth, json={"budget_limit_usd": "0.05"}
    )
    assert r.status_code == 200
    await build_worker(sessionmaker, gw, checkpoint_saver).drain()
    d = await detail(client, auth, run["id"])
    assert d["status"] == "succeeded" and len(anthropic.calls) == 1
    assert float(d["cost_usd"]) > 0


async def test_cancel_queued_and_running(client, auth, sessionmaker, gateway, worker):
    wf = await install_report_workflow(client, auth)
    queued = await start(client, auth, wf["id"])
    r = await client.post(f"/api/workflow-runs/{queued['id']}/cancel", headers=auth)
    assert r.json()["status"] == "cancelled"
    assert await worker.claim() is None
    r = await client.post(f"/api/workflow-runs/{queued['id']}/cancel", headers=auth)
    assert r.status_code == 409

    running = await start(client, auth, wf["id"])
    run_id = await worker.claim()
    await client.post(f"/api/workflow-runs/{running['id']}/cancel", headers=auth)
    assert await worker.process(run_id) == "cancelled"
    d = await detail(client, auth, running["id"])
    assert {s["status"] for s in d["steps"]} == {"cancelled", "skipped"} or {
        s["status"] for s in d["steps"]
    } == {"cancelled"}


async def test_several_workflows_run_at_once(
    client, auth, sessionmaker, gateway, provider, checkpoint_saver
):
    wf = await install_report_workflow(client, auth)
    runs = [await start(client, auth, wf["id"]) for _ in range(3)]
    w = build_worker(sessionmaker, gateway, checkpoint_saver, concurrency=3, poll_seconds=0.05)
    stop = asyncio.Event()
    loop_task = asyncio.create_task(w.run_forever(stop))
    for _ in range(200):
        statuses = [(await detail(client, auth, r["id"]))["status"] for r in runs]
        if all(s == "succeeded" for s in statuses):
            break
        await asyncio.sleep(0.05)
    stop.set()
    await loop_task
    assert statuses == ["succeeded"] * 3
    assert provider.max_active > 2  # steps from different runs overlapped


async def test_two_workers_never_claim_the_same_run(
    client, auth, sessionmaker, gateway, checkpoint_saver
):
    wf = await install_report_workflow(client, auth)
    for _ in range(4):
        await start(client, auth, wf["id"])
    workers = [
        build_worker(sessionmaker, gateway, checkpoint_saver, worker_id=f"w{i}") for i in range(4)
    ]
    claimed = await asyncio.gather(*(w.claim() for w in workers))
    assert None not in claimed and len(set(claimed)) == 4


async def test_definition_validation_and_isolation(client, auth, gateway):
    agent = (await client.post("/api/agent-templates/research-brief/install", headers=auth)).json()
    step = {"title": "t", "agent_id": agent["id"]}
    bad = [
        [{**step, "key": "a", "depends_on": ["b"]}, {**step, "key": "b", "depends_on": ["a"]}],
        [{**step, "key": "a", "depends_on": ["missing"]}],
        [{**step, "key": "a"}, {**step, "key": "a"}],
        [{**step, "key": "Bad Key"}],
    ]
    for steps in bad:
        r = await client.post(
            "/api/workflows", headers=auth, json={"name": "x", "definition": {"steps": steps}}
        )
        assert r.status_code == 422, steps

    other, _ = await register_and_login(client, email="other@example.com")
    r = await client.post(
        "/api/workflows",
        headers=other,
        json={"name": "steal", "definition": {"steps": [{**step, "key": "a"}]}},
    )
    assert r.status_code == 422 and "Unknown agent" in r.json()["detail"]

    wf = (
        await client.post(
            "/api/workflows",
            headers=auth,
            json={"name": "mine", "definition": {"steps": [{**step, "key": "a"}]}},
        )
    ).json()
    run = await start(client, auth, wf["id"])
    assert (await client.get(f"/api/workflows/{wf['id']}", headers=other)).status_code == 404
    assert (await client.get(f"/api/workflow-runs/{run['id']}", headers=other)).status_code == 404
    assert (await client.get("/api/workflow-runs", headers=other)).json() == []
    # Active runs block deletion.
    assert (await client.delete(f"/api/workflows/{wf['id']}", headers=auth)).status_code == 409


async def test_orchestrator_plans_with_model(client, auth, sessionmaker, gateway, provider, worker):
    await install_report_workflow(client, auth)  # installs the three agents

    def reply(title, req):
        if "TraceForge orchestrator" in req.system:
            return (
                "Here is the plan:\n```json\n"
                '{"name": "Vector DB study", "steps": ['
                '{"key": "pros", "title": "Pros", "agent": "Research Brief Agent", '
                '"instructions": "pros"},'
                '{"key": "cons", "title": "Cons", "agent": "research brief agent", '
                '"instructions": "cons"},'
                '{"key": "review", "title": "Review", "agent": "Critical Reviewer Agent", '
                '"depends_on": ["pros", "cons"]}]}\n```'
            )
        return f"{title} done"

    provider.script = reply
    r = await client.post(
        "/api/orchestrator/run",
        headers=auth,
        json={"objective": "Evaluate pgvector against a dedicated vector database."},
    )
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["plan_source"] == "planner:model"
    steps = body["workflow"]["definition"]["steps"]
    assert [s["key"] for s in steps] == ["pros", "cons", "review"]
    assert steps[2]["depends_on"] == ["pros", "cons"]
    await worker.drain()
    d = await detail(client, auth, body["run"]["id"])
    assert d["status"] == "succeeded" and d["output"] == "## Review\n\nReview done"

    # The planner call went through the gateway and is in the usage ledger.
    usage = (await client.get("/api/usage/summary", headers=auth)).json()
    assert usage["total_calls"] == 4


async def test_orchestrator_falls_back_to_rules_and_labels_demo(
    client, auth, sessionmaker, checkpoint_saver
):
    from tests.conftest import FakeOllama, build_gateway

    gw = build_gateway(sessionmaker, ollama=FakeOllama(reachable=False))  # demo only
    app.state.gateway, app.state.runtime = gw, AgentRuntime(gw)
    for key in ("research-brief", "critical-reviewer", "report-writer"):
        await client.post(f"/api/agent-templates/{key}/install", headers=auth)
    r = await client.post(
        "/api/orchestrator/plan",
        headers=auth,
        json={"objective": "Research the risks of local LLMs and review the findings"},
    )
    plan = r.json()
    assert plan["source"] == "planner:rules"
    assert any("demo provider" in n for n in plan["notes"])
    keys = [s["key"] for s in plan["definition"]["steps"]]
    assert keys[0] == "research_brief" and keys[-1] == "critical_reviewer"
    assert plan["definition"]["steps"][-1]["depends_on"] == [keys[-2]]

    r = await client.post(
        "/api/orchestrator/run",
        headers=auth,
        json={"objective": "Research the risks of local LLMs and review the findings"},
    )
    run_id = r.json()["run"]["id"]
    await build_worker(sessionmaker, gw, checkpoint_saver).drain()
    d = await detail(client, auth, run_id)
    assert d["status"] == "succeeded" and d["is_demo_output"] is True
    assert "[DEMO OUTPUT" in d["output"]

    r = await client.post(
        "/api/orchestrator/plan", headers=auth, json={"objective": "bake sourdough bread"}
    )
    assert r.status_code == 422 and "None of your active agents" in r.json()["detail"]


async def test_events_and_messages_survive_in_database(client, auth, sessionmaker, gateway, worker):
    wf = await install_report_workflow(client, auth)
    run = await start(client, auth, wf["id"])
    await worker.drain()
    async with sessionmaker() as s:
        n_events = len(
            list(
                (
                    await s.execute(select(WorkflowEvent).where(WorkflowEvent.run_id == run["id"]))
                ).scalars()
            )
        )
        n_msgs = len(
            list(
                (
                    await s.execute(select(AgentMessage).where(AgentMessage.run_id == run["id"]))
                ).scalars()
            )
        )
        steps = list(
            (
                await s.execute(select(WorkflowStepRun).where(WorkflowStepRun.run_id == run["id"]))
            ).scalars()
        )
    assert n_events >= 10 and n_msgs == 5 and all(st.completed_at for st in steps)
