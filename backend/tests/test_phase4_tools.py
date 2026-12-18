"""Phase 4 tools: public search APIs (mocked), workspace tools and email sending."""

from __future__ import annotations

import uuid
from email.message import EmailMessage

import pytest
from sqlalchemy import select

from app.models import JobApplication, OutboxMessage, ResearchContact, User
from app.tools.base import ToolContext, ToolError
from app.tools.email import EmailSend, EmailSendInput
from app.tools.extract import extract_records, is_demo, keywords
from app.tools.registry import get_registry
from app.tools.research import (
    ArxivInput,
    ArxivSearch,
    JobSearch,
    JobSearchInput,
    ScholarAuthors,
    ScholarInput,
    ScholarWorks,
)
from app.tools.workspace import (
    ContactsSave,
    ContactsSaveInput,
    JobsSaveInput,
    JobsSavePack,
)
from tests.phase4_fakes import FakeWeb, public_resolver


@pytest.fixture
def web():
    return FakeWeb()


async def ctx_for(sessionmaker, user_id=None):
    session = sessionmaker()
    return session, ToolContext(session, user_id or uuid.uuid4(), None, None, "step")


async def user_id_of(sessionmaker, email="owner@example.com") -> uuid.UUID:
    async with sessionmaker() as s:
        return (await s.execute(select(User.id).where(User.email == email))).scalar_one()


# ---------- helpers ----------


def test_keywords_drop_filler_words():
    assert keywords("Find me senior Python backend roles with FastAPI, remote please") == [
        "senior",
        "python",
        "backend",
        "fastapi",
        "remote",
    ]


def test_extract_records_uses_last_json_block_and_ignores_bad_json():
    text = (
        'draft ```json\n[{"id": "J1"}]\n``` then ```json\n{not json}\n```'
        ' final ```json\n{"picks": [{"id": "J2", "fit_score": 90}]}\n```'
    )
    assert extract_records(text) == [{"id": "J2", "fit_score": 90}]
    assert extract_records("no json here") == []
    assert is_demo("x", "[DEMO OUTPUT: no AI model] y") and not is_demo("real")


# ---------- public search tools ----------


async def test_job_search_ranks_filters_and_labels(sessionmaker, web):
    tool = JobSearch(transport=web.transport, resolver=public_resolver)
    session, ctx = await ctx_for(sessionmaker)
    async with session:
        result = await tool.run(
            ctx,
            JobSearchInput(query="Senior Python backend engineer with FastAPI", location="Berlin"),
        )
    text = result.text
    # The best match ranks first; non-matching and wrong-city on-site jobs are dropped.
    assert "[J1] Backend Engineer (Python/FastAPI) at Acme Data" in text
    assert "Senior Backend Engineer at Spree GmbH" in text
    assert "Product Designer" not in text
    assert "Isar AG" not in text  # on site in Munich, search was for Berlin
    assert "alert(1)" not in text  # scripts stripped from descriptions
    records = extract_records(text)
    assert [r["id"] for r in records] == [f"J{i}" for i in range(1, len(records) + 1)]
    assert {r["source"] for r in records} == {"remotive", "arbeitnow"}
    remotive = next(r for r in web.requests if r.url.host == "remotive.com")
    assert remotive.url.params["search"] == "senior python backend"
    assert result.untrusted


async def test_job_search_reports_one_source_down_and_fails_when_all_are(sessionmaker):
    web = FakeWeb(fail={"remotive.com"})
    tool = JobSearch(transport=web.transport, resolver=public_resolver)
    session, ctx = await ctx_for(sessionmaker)
    async with session:
        result = await tool.run(ctx, JobSearchInput(query="python backend"))
        assert "remotive could not be searched" in result.text
        assert "Spree GmbH" in result.text
        web.fail.add("www.arbeitnow.com")
        with pytest.raises(ToolError):
            await tool.run(ctx, JobSearchInput(query="python backend"))


async def test_openalex_works_and_authors(sessionmaker, web):
    session, ctx = await ctx_for(sessionmaker)
    async with session:
        works = await ScholarWorks(transport=web.transport, resolver=public_resolver).run(
            ctx, ScholarInput(query="graph neural networks for drug discovery", limit=5)
        )
        authors = await ScholarAuthors(transport=web.transport, resolver=public_resolver).run(
            ctx, ScholarInput(query="graph neural networks for drug discovery")
        )
    assert "[W1] Message passing networks" in works.text
    assert "Abstract: Graph networks for molecules" in works.text
    # Two papers as last author ranks Dr. Ada Graph first.
    first = extract_records(authors.text)[0]
    assert first["id"] == "A1" and first["name"] == "Dr. Ada Graph"
    assert first["institution"] == "Uni of Somewhere"
    assert "Emails are not available" in authors.text
    for request in web.requests:
        assert "mailto" not in request.url.params  # no user address goes to OpenAlex


async def test_arxiv_parses_atom_and_soft_fails(sessionmaker, web):
    tool = ArxivSearch(transport=web.transport, resolver=public_resolver)
    session, ctx = await ctx_for(sessionmaker)
    async with session:
        result = await tool.run(ctx, ArxivInput(query="graph transformers molecules"))
        assert "[X1] Graph transformers for molecules (2026-01-05)" in result.text
        assert "not peer reviewed" in result.text
        web.fail.add("export.arxiv.org")
        soft = await tool.run(ctx, ArxivInput(query="graph transformers", soft_fail=True))
        assert "arXiv could not be reached" in soft.text
        with pytest.raises(ToolError):
            await tool.run(ctx, ArxivInput(query="graph transformers"))


# ---------- workspace tools ----------

SEARCH_OUTPUT = (
    "[J1] Backend Engineer\n```json\n"
    '[{"id": "J1", "title": "Backend Engineer", "company": "Acme", "location": "EU", '
    '"url": "https://jobs.example/1", "source": "remotive", "external_id": "1"}, '
    '{"id": "J2", "title": "Data Engineer", "company": "Beta", "location": "EU", '
    '"url": "https://jobs.example/2", "source": "remotive", "external_id": "2"}]\n```'
)


async def test_save_pack_only_saves_postings_from_the_search(client, auth, sessionmaker):
    uid = await user_id_of(sessionmaker)
    shortlist = (
        "## Shortlist\n```json\n"
        '[{"id": "J2", "fit_score": 91, "reasons": "SQL and Python", "gaps": "Spark"},'
        ' {"id": "J7", "fit_score": 99, "reasons": "made up"}]\n```'
    )
    session, ctx = await ctx_for(sessionmaker, uid)
    async with session:
        result = await JobsSavePack().run(
            ctx,
            JobsSaveInput(
                search=SEARCH_OUTPUT,
                shortlist=shortlist,
                resume="## Tailored resume\nMine",
                cover_letter="## Cover letter\nHello",
            ),
        )
        await session.commit()
        assert "Ignored shortlist entries that are not in the search results: J7" in result.text
        apps = (await session.execute(select(JobApplication))).scalars().all()
    assert len(apps) == 1
    app = apps[0]
    assert (app.title, app.company, app.status, app.fit_score) == (
        "Data Engineer",
        "Beta",
        "prepared",
        91,
    )
    assert "Gaps: Spark" in app.fit_notes
    assert app.resume_draft.endswith("Mine") and not app.is_demo

    # A later run never moves a job the user marked as applied back to "prepared".
    r = await client.patch(f"/api/applications/{app.id}", headers=auth, json={"status": "applied"})
    assert r.json()["status"] == "applied" and r.json()["applied_at"]
    session, ctx = await ctx_for(sessionmaker, uid)
    async with session:
        await JobsSavePack().run(
            ctx, JobsSaveInput(search=SEARCH_OUTPUT, shortlist=shortlist, resume="new")
        )
        await session.commit()
        again = await session.get(JobApplication, app.id)
        assert again.status == "applied"


async def test_save_pack_without_shortlist_keeps_raw_results_marked_demo(
    client, auth, sessionmaker
):
    uid = await user_id_of(sessionmaker)
    session, ctx = await ctx_for(sessionmaker, uid)
    async with session:
        result = await JobsSavePack().run(
            ctx,
            JobsSaveInput(search=SEARCH_OUTPUT, shortlist="[DEMO OUTPUT: no AI model] text"),
        )
        await session.commit()
        apps = (await session.execute(select(JobApplication))).scalars().all()
    assert {a.status for a in apps} == {"found"} and len(apps) == 2
    assert all(a.is_demo for a in apps)
    assert "marked as demo content" in result.text


async def test_contacts_save_creates_contacts_and_unaddressed_drafts(client, auth, sessionmaker):
    uid = await user_id_of(sessionmaker)
    authors = (
        "```json\n"
        '[{"id": "A1", "name": "Dr. Ada Graph", "institution": "Uni X", '
        '"openalex_id": "https://openalex.org/A900", "url": "https://openalex.org/A900", '
        '"papers": ["Paper one (2025)"]}]\n```'
    )
    shortlist = (
        '```json\n[{"id": "A1", "fit_score": 80, "reasons": "GNNs", "topics": ["GNN"]}]\n```'
    )
    outreach = (
        '```json\n[{"id": "A1", "subject": "PhD enquiry", "body": "Dear Dr. Graph, ..."},'
        ' {"id": "A5", "subject": "x", "body": "nobody"}]\n```'
    )
    session, ctx = await ctx_for(sessionmaker, uid)
    async with session:
        await ContactsSave().run(
            ctx, ContactsSaveInput(authors=authors, shortlist=shortlist, outreach=outreach)
        )
        await session.commit()
        contacts = (await session.execute(select(ResearchContact))).scalars().all()
        drafts = (await session.execute(select(OutboxMessage))).scalars().all()
    assert [(c.name, c.status, c.fit_score) for c in contacts] == [
        ("Dr. Ada Graph", "shortlisted", 80)
    ]
    assert len(drafts) == 1
    assert drafts[0].to_address == "" and drafts[0].status == "draft"
    assert drafts[0].contact_id == contacts[0].id


# ---------- email.send ----------


def test_email_send_is_registered_switched_off_and_external():
    tool = get_registry().get("email.send")
    info = tool.describe()
    assert info["enabled"] is False and info["always_needs_approval"] is True
    assert "switched off" in info["disabled_reason"]


async def test_email_send_uses_vault_secrets_and_marks_outbox_sent(client, auth, sessionmaker):
    for name, value in (("smtp_username", "me@example.org"), ("smtp_password", "pw-123456")):
        r = await client.post("/api/secrets", headers=auth, json={"name": name, "value": value})
        assert r.status_code == 201, r.text
    uid = await user_id_of(sessionmaker)
    sent: list[tuple[EmailMessage, str, str]] = []

    async def fake_sender(message, username, password):
        sent.append((message, username, password))

    async with sessionmaker() as s:
        draft = OutboxMessage(owner_id=uid, subject="Hi", body="Draft body")
        s.add(draft)
        await s.commit()
        draft_id = draft.id
    session, ctx = await ctx_for(sessionmaker, uid)
    async with session:
        result = await EmailSend(enabled=True, sender=fake_sender).run(
            ctx,
            EmailSendInput(
                to_address="prof@uni.example",
                subject="PhD enquiry",
                body="Hello",
                outbox_message_id=draft_id,
            ),
        )
        await session.commit()
        draft = await session.get(OutboxMessage, draft_id)
    assert draft.status == "sent" and draft.to_address == "prof@uni.example"
    message, username, password = sent[0]
    assert (username, password) == ("me@example.org", "pw-123456")
    assert message["To"] == "prof@uni.example"
    assert "pw-123456" not in result.text
