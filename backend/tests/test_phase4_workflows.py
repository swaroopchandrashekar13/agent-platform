"""Phase 4 end to end: the three workflows, the workspace API and email gating."""

from __future__ import annotations

import re

import pytest
from sqlalchemy import select

from app.agents.runtime import AgentRuntime
from app.main import app
from app.models import ToolCall
from app.tools.email import EmailSend
from app.tools.registry import get_registry
from tests.conftest import build_worker, register_and_login
from tests.phase4_fakes import FakeWeb, install_fake_web
from tests.scripted import ScriptedProvider, scripted_gateway

PROFILE = {
    "full_name": "Sam Rivera",
    "headline": "Backend engineer",
    "summary": "Five years building Python services.",
    "skills": ["Python", "FastAPI", "PostgreSQL", "Python"],
    "experience": "Backend Engineer at Northwind (2021-2026): FastAPI services on PostgreSQL.",
    "education": "BSc Computer Science",
    "research_interests": ["graph neural networks", "drug discovery"],
    "job_preferences": {"locations": ["Berlin"], "remote_only": False},
}


def content(request) -> str:
    return "\n".join(m.content for m in request.messages)


def first_id(text: str, title: str, prefix: str) -> str:
    m = re.search(rf"\[({prefix}\d+)\] {re.escape(title)}", text)
    assert m, f"{title} not in input"
    return m.group(1)


def script(title: str, request) -> str:
    text = content(request)
    if title == "Score and shortlist postings":
        jid = first_id(text, "Backend Engineer (Python/FastAPI)", "J")
        return (
            f"## Shortlist\n1. [{jid}] Backend Engineer, fit 88\n## Not recommended\n- none\n"
            f'```json\n[{{"id": "{jid}", "fit_score": 88, "reasons": "FastAPI and '
            'PostgreSQL in profile", "gaps": "none"}, {"id": "J99", "fit_score": 95}]\n```'
        )
    if title == "Tailor the resume (first draft)":
        return "## Tailored resume\nSam Rivera. Kubernetes expert.\n## Gaps\n- none"
    if title == "Honesty check of the resume":
        return (
            "## Unsupported claims\n- 'Kubernetes expert' is not in the profile\n"
            "## Required fixes\n1. Remove it\nVERDICT: NEEDS WORK"
        )
    if title == "Final tailored resume":
        return "## Tailored resume\nSam Rivera. FastAPI and PostgreSQL.\n## Gaps\n- Kubernetes"
    if title == "Cover letter":
        return "## Cover letter\nDear Acme Data team, ...\n## Notes for the candidate\n- check"
    if title == "Match professors to your interests":
        aid = first_id(text, "Dr. Ada Graph", "A")
        return (
            f"## Shortlist\n1. [{aid}] Dr. Ada Graph\n## Caveats\n- openings unknown\n"
            f'```json\n[{{"id": "{aid}", "fit_score": 84, "reasons": "W1 and W2", '
            '"topics": ["GNN"]}]\n```'
        )
    if title == "Check the shortlist against the sources":
        return "## Strengths\nok\n## Problems\nnone\n## Required fixes\nnone\nVERDICT: APPROVED"
    if title == "Draft outreach emails":
        aid = first_id(text, "Dr. Ada Graph", "A")
        return (
            "## Drafts\nDr. Ada Graph: PhD enquiry\n"
            f'```json\n[{{"id": "{aid}", "subject": "PhD enquiry about graph learning", '
            '"body": "Dear Dr. Graph, I read your paper on message passing networks..."}]\n```'
        )
    if title == "Analyse the sources":
        return "## Answer\nUse retrieval checks [K1][W1].\n## Findings\n- Checks help [K1]"
    if title == "Fact-check the citations":
        return "## Checked claims\n- supported\n## Required fixes\nnone\nVERDICT: APPROVED"
    if title == "Final cited report":
        return (
            "## Executive summary\nRetrieval checks reduce hallucinations [K1].\n"
            "## References\n[K1] My RAG notes"
        )
    return f"## Summary\nOutput of {title}."


@pytest.fixture
def provider():
    return ScriptedProvider(script)


@pytest.fixture
def gateway(sessionmaker, provider):
    gw = scripted_gateway(sessionmaker, provider)
    app.state.gateway, app.state.runtime = gw, AgentRuntime(gw)
    return gw


@pytest.fixture
def worker(sessionmaker, gateway, checkpoint_saver):
    return build_worker(sessionmaker, gateway, checkpoint_saver)


@pytest.fixture
def registry():
    reg = get_registry()
    saved = dict(reg._tools)
    yield reg
    reg._tools.clear()
    reg._tools.update(saved)


@pytest.fixture
def web(registry):
    w = FakeWeb()
    install_fake_web(registry, w)
    return w


async def install(client, auth, key: str) -> dict:
    r = await client.post(f"/api/workflow-templates/{key}/install", headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


async def start(client, auth, wf_id: str, objective: str) -> dict:
    r = await client.post(
        f"/api/workflows/{wf_id}/runs", headers=auth, json={"objective": objective}
    )
    assert r.status_code == 202, r.text
    return r.json()


async def detail(client, auth, run_id) -> dict:
    return (await client.get(f"/api/workflow-runs/{run_id}", headers=auth)).json()


async def approve_pending(client, auth, worker, run_id) -> list[str]:
    """Approve each step that waits, in order, and return their step keys."""
    approved = []
    for _ in range(10):
        await worker.drain()
        pending = (
            await client.get(
                "/api/approvals", headers=auth, params={"status": "pending", "run_id": run_id}
            )
        ).json()
        if not pending:
            break
        for a in pending:
            assert a["kind"] == "step_output"
            r = await client.post(f"/api/approvals/{a['id']}/approve", headers=auth, json={})
            assert r.status_code == 200, r.text
            approved.append(a["step_key"])
    return approved


def by_key(d: dict) -> dict[str, dict]:
    return {s["step_key"]: s for s in d["steps"]}


async def no_external_calls(sessionmaker) -> None:
    async with sessionmaker() as s:
        tools = set((await s.execute(select(ToolCall.tool))).scalars())
    assert "email.send" not in tools


# ---------- templates ----------


async def test_phase4_templates_are_listed_and_install_tool_agents(client, auth):
    keys = {t["key"] for t in (await client.get("/api/workflow-templates", headers=auth)).json()}
    assert {"job-application-prep", "phd-professor-discovery", "ai-research-assistant"} <= keys
    await install(client, auth, "job-application-prep")
    agents = {a["template_key"]: a for a in (await client.get("/api/agents", headers=auth)).json()}
    assert set(agents["job-scout"]["tools"]) == {"profile.read", "jobs.search", "jobs.save_pack"}
    assert agents["resume-tailor"]["tools"] == []

    # If the user takes a needed tool away, a fresh agent is installed instead of reusing it.
    await client.patch(
        f"/api/agents/{agents['job-scout']['id']}", headers=auth, json={"tools": ["jobs.search"]}
    )
    await install(client, auth, "job-application-prep")
    scouts = [
        a
        for a in (await client.get("/api/agents", headers=auth)).json()
        if a["template_key"] == "job-scout"
    ]
    assert len(scouts) == 2


# ---------- workflow 1: job research and application preparation ----------


async def test_job_workflow_needs_a_profile(client, auth, worker, web):
    wf = await install(client, auth, "job-application-prep")
    run = await start(client, auth, wf["id"], "Senior Python backend engineer, FastAPI")
    await worker.drain()
    d = await detail(client, auth, run["id"])
    assert d["status"] == "failed"
    steps = by_key(d)
    assert "Fill it in on the Profile page" in steps["profile"]["error"]
    assert steps["save"]["status"] == "skipped"
    assert web.requests == []  # nothing was searched


async def test_job_workflow_end_to_end(client, auth, worker, provider, web, sessionmaker):
    assert (await client.put("/api/profile", headers=auth, json=PROFILE)).status_code == 200
    wf = await install(client, auth, "job-application-prep")
    run = await start(client, auth, wf["id"], "Senior Python backend engineer roles, FastAPI")
    approved = await approve_pending(client, auth, worker, run["id"])
    assert approved == ["resume", "cover_letter"]
    d = await detail(client, auth, run["id"])
    assert d["status"] == "succeeded", d
    assert not d["is_demo_output"]

    # The final resume step saw the honesty review and the profile.
    final_input = next(
        content(r) for r in provider.requests if "Your step: Final tailored resume" in content(r)
    )
    assert "VERDICT: NEEDS WORK" in final_input and "Northwind" in final_input
    # The search used the profile's preferred location: the Munich on-site job was dropped.
    assert "Isar AG" not in by_key(d)["search"]["output"]

    apps = (await client.get("/api/applications", headers=auth)).json()
    assert len(apps) == 1  # J99 was invented by the agent and ignored
    top = apps[0]
    assert top["title"] == "Backend Engineer (Python/FastAPI)" and top["company"] == "Acme Data"
    assert top["status"] == "prepared" and top["fit_score"] == 88
    assert "Kubernetes expert" not in top["resume_draft"]
    assert top["cover_letter_draft"].startswith("## Cover letter")
    assert "Nothing was submitted" in d["output"]
    await no_external_calls(sessionmaker)


# ---------- workflow 2: PhD research and professor discovery ----------


async def test_phd_workflow_end_to_end(client, auth, worker, web, sessionmaker):
    await client.put("/api/profile", headers=auth, json=PROFILE)
    wf = await install(client, auth, "phd-professor-discovery")
    run = await start(client, auth, wf["id"], "Graph neural networks for drug discovery")
    assert await approve_pending(client, auth, worker, run["id"]) == ["outreach"]
    d = await detail(client, auth, run["id"])
    assert d["status"] == "succeeded", d
    assert set(web.hosts()) == {"api.openalex.org", "export.arxiv.org"}

    contacts = (await client.get("/api/research-contacts", headers=auth)).json()
    assert [(c["name"], c["status"], c["fit_score"]) for c in contacts] == [
        ("Dr. Ada Graph", "shortlisted", 84)
    ]
    assert "Message passing networks" in contacts[0]["evidence"]
    outbox = (await client.get("/api/outbox", headers=auth)).json()
    assert outbox["sending_enabled"] is False
    [draft] = outbox["items"]
    assert draft["status"] == "draft" and draft["to_address"] == ""
    assert draft["subject"] == "PhD enquiry about graph learning"
    await no_external_calls(sessionmaker)


async def test_phd_workflow_survives_arxiv_outage(client, auth, worker, registry):
    web = FakeWeb(fail={"export.arxiv.org"})
    install_fake_web(registry, web)
    await client.put("/api/profile", headers=auth, json=PROFILE)
    wf = await install(client, auth, "phd-professor-discovery")
    run = await start(client, auth, wf["id"], "Graph neural networks for drug discovery")
    await approve_pending(client, auth, worker, run["id"])
    d = await detail(client, auth, run["id"])
    assert d["status"] == "succeeded"
    assert "arXiv could not be reached" in by_key(d)["preprints"]["output"]


# ---------- workflow 3: AI research assistant ----------


async def test_research_assistant_end_to_end(client, auth, worker, web, provider):
    r = await client.post(
        "/api/knowledge",
        headers=auth,
        json={"title": "My RAG notes", "content": "Hallucinations drop with retrieval checks."},
    )
    assert r.status_code == 201
    wf = await install(client, auth, "ai-research-assistant")
    run = await start(client, auth, wf["id"], "How to reduce hallucinations in retrieval systems")
    assert await approve_pending(client, auth, worker, run["id"]) == ["report"]
    d = await detail(client, auth, run["id"])
    assert d["status"] == "succeeded", d
    assert d["output"].startswith("## Executive summary")
    assert "[K1] My RAG notes" in by_key(d)["notes"]["output"]
    analysis_input = next(
        content(r) for r in provider.requests if "Your step: Analyse the sources" in content(r)
    )
    assert "[W1]" in analysis_input and "[X1]" in analysis_input

    docs = (await client.get("/api/knowledge", headers=auth, params={"q": "hallucinations"})).json()
    titles = {doc["title"] for doc in docs}
    assert "Research report: How to reduce hallucinations in retrieval systems" in titles


# ---------- email.send in a workflow ----------


async def test_email_send_step_is_denied_while_sending_is_off(client, auth, worker):
    agent = (
        await client.post(
            "/api/agents",
            headers=auth,
            json={"name": "Mailer", "role": "x", "system_prompt": "x", "tools": ["email.send"]},
        )
    ).json()
    wf = (
        await client.post(
            "/api/workflows",
            headers=auth,
            json={
                "name": "Send",
                "definition": {
                    "steps": [
                        {
                            "key": "send",
                            "title": "Send",
                            "kind": "tool",
                            "tool": "email.send",
                            "agent_id": agent["id"],
                            "tool_args": {
                                "to_address": "a@example.org",
                                "subject": "s",
                                "body": "b",
                            },
                        }
                    ]
                },
            },
        )
    ).json()
    run = await start(client, auth, wf["id"], "send it")
    await worker.drain()
    d = await detail(client, auth, run["id"])
    assert d["status"] == "failed"
    assert "switched off" in by_key(d)["send"]["error"]
    assert (await client.get("/api/approvals", headers=auth)).json() == []


async def test_email_send_waits_for_approval_when_enabled(client, auth, worker, registry):
    sent = []

    async def fake_sender(message, username, password):
        sent.append(message["To"])

    registry.replace(EmailSend(enabled=True, sender=fake_sender))
    for name in ("smtp_username", "smtp_password"):
        await client.post("/api/secrets", headers=auth, json={"name": name, "value": "v-123456"})
    agent = (
        await client.post(
            "/api/agents",
            headers=auth,
            json={
                "name": "Mailer",
                "role": "x",
                "system_prompt": "x",
                "tools": ["email.send"],
                "approval_required": False,
            },
        )
    ).json()
    wf = (
        await client.post(
            "/api/workflows",
            headers=auth,
            json={
                "name": "Send",
                "definition": {
                    "steps": [
                        {
                            "key": "send",
                            "title": "Send",
                            "kind": "tool",
                            "tool": "email.send",
                            "agent_id": agent["id"],
                            "tool_args": {
                                "to_address": "a@example.org",
                                "subject": "Hello",
                                "body": "About {objective}",
                            },
                        }
                    ]
                },
            },
        )
    ).json()
    run = await start(client, auth, wf["id"], "the project")
    await worker.drain()
    assert (await detail(client, auth, run["id"]))["status"] == "awaiting_approval"
    assert sent == []  # even with approval_required off, external tools always ask
    [approval] = (await client.get("/api/approvals", headers=auth)).json()
    assert approval["risk"] == "high"
    assert "Send email to a@example.org" in approval["summary"]
    await client.post(
        f"/api/approvals/{approval['id']}/approve",
        headers=auth,
        json={
            "edited_payload": {
                "args": {"to_address": "b@example.org", "subject": "Hello", "body": "Edited"}
            }
        },
    )
    await worker.drain()
    assert (await detail(client, auth, run["id"]))["status"] == "succeeded"
    assert sent == ["b@example.org"]


# ---------- workspace API ----------


async def test_profile_api_and_isolation(client, auth):
    empty = (await client.get("/api/profile", headers=auth)).json()
    assert empty["complete_for"] == {
        "job-application-prep": False,
        "phd-professor-discovery": False,
    }
    saved = (await client.put("/api/profile", headers=auth, json=PROFILE)).json()
    assert saved["skills"] == ["Python", "FastAPI", "PostgreSQL"]  # de-duplicated
    assert all(saved["complete_for"].values())
    other, _ = await register_and_login(client, "other@example.com")
    assert (await client.get("/api/profile", headers=other)).json()["full_name"] == ""


async def test_knowledge_api_search_and_isolation(client, auth):
    for title, body in (
        ("Transformer notes", "Attention is computed over all tokens in the sequence."),
        ("Cooking", "Boil pasta for nine minutes."),
    ):
        await client.post("/api/knowledge", headers=auth, json={"title": title, "content": body})
    hits = (await client.get("/api/knowledge", headers=auth, params={"q": "tokens"})).json()
    assert [h["title"] for h in hits] == ["Transformer notes"]
    assert "«tokens»" in hits[0]["snippet"]
    # Partial words fall back to a substring match.
    hits = (await client.get("/api/knowledge", headers=auth, params={"q": "atten"})).json()
    assert [h["title"] for h in hits] == ["Transformer notes"]
    other, _ = await register_and_login(client, "other@example.com")
    assert (await client.get("/api/knowledge", headers=other, params={"q": "tokens"})).json() == []
    doc_id = hits[0]["id"]
    assert (await client.get(f"/api/knowledge/{doc_id}", headers=other)).status_code == 404
    assert (await client.delete(f"/api/knowledge/{doc_id}", headers=auth)).status_code == 204
    actions = {a["action"] for a in (await client.get("/api/audit", headers=auth)).json()}
    assert "knowledge.deleted" in actions


async def test_applications_and_outbox_api(client, auth):
    body = {"title": "Platform Engineer", "company": "Gamma", "url": "https://jobs.example/9"}
    r = await client.post("/api/applications", headers=auth, json=body)
    assert r.status_code == 201
    assert (await client.post("/api/applications", headers=auth, json=body)).status_code == 409
    app_id = r.json()["id"]
    r = await client.patch(
        f"/api/applications/{app_id}", headers=auth, json={"status": "interview"}
    )
    assert r.json()["status"] == "interview"
    listed = (
        await client.get("/api/applications", headers=auth, params={"status": "interview"})
    ).json()
    assert [a["id"] for a in listed] == [app_id]

    outbox = (await client.get("/api/outbox", headers=auth)).json()
    assert outbox["items"] == [] and "switched off" in outbox["sending_note"]
