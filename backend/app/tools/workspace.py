"""Tools that read and write the user's own TraceForge workspace.

Nothing here leaves the platform. Writes create or update rows the user can see and edit on
the Knowledge base, Applications and Outreach pages.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from app.models import (
    ApplicationStatus,
    ContactStatus,
    JobApplication,
    KnowledgeDocument,
    OutboxMessage,
    ResearchContact,
)
from app.models.workspace import MAX_DOCUMENT_CHARS
from app.tools.base import Permission, Tool, ToolContext, ToolError, ToolResult
from app.tools.extract import (
    as_score,
    clean_id,
    extract_records,
    index_by_id,
    is_demo,
)
from app.workspace.knowledge import search_documents
from app.workspace.profile import FIELD_LABELS, get_profile, is_filled, render_profile

# Statuses the user has moved past "shortlisted"; a new run must not move them back.
_APPLICATION_ORDER = [s.value for s in ApplicationStatus]


def _advance(current: str, new: str) -> str:
    if current not in ("found", "shortlisted", "prepared"):
        return current  # applied, interview, offer, rejected, withdrawn are the user's
    return new if _APPLICATION_ORDER.index(new) > _APPLICATION_ORDER.index(current) else current


# ---------------------------------------------------------------- profile


class ProfileReadInput(BaseModel):
    # Fail the step unless at least one of these profile fields is filled in.
    required_any: list[str] = Field(default_factory=list, max_length=10)


class ProfileRead(Tool):
    name = "profile.read"
    description = (
        "Read the user's own profile (skills, experience, education, resume, research "
        "interests, job preferences). This is the only source agents may use for facts about "
        "the user."
    )
    permission = Permission.read
    input_model = ProfileReadInput
    output_description = "The profile as Markdown sections"
    rate_limit_per_minute = 60

    async def run(self, ctx: ToolContext, args: ProfileReadInput) -> ToolResult:
        profile = await get_profile(ctx.session, ctx.user_id)
        wanted = [f for f in args.required_any if f in FIELD_LABELS]
        if wanted and not any(is_filled(profile, f) for f in wanted):
            names = " or ".join(FIELD_LABELS[f] for f in wanted)
            raise ToolError(
                f"Your profile needs {names} before this workflow can run. Fill it in on the "
                "Profile page, then start the run again."
            )
        # The user's own words: trusted as theirs, but still handed to agents as data.
        return ToolResult(
            text="Candidate profile (written by the user):\n\n" + render_profile(profile),
            untrusted=False,
        )


# ---------------------------------------------------------------- knowledge base


class KnowledgeSearchInput(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    limit: int = Field(default=8, ge=1, le=30)


class KnowledgeSearch(Tool):
    name = "kb.search"
    description = (
        "Full-text search of the user's knowledge base (notes, saved papers, earlier reports). "
        "Returns matching documents with ids K1, K2, ..."
    )
    permission = Permission.read
    input_model = KnowledgeSearchInput
    output_description = "Numbered documents with snippets"
    rate_limit_per_minute = 60

    async def run(self, ctx: ToolContext, args: KnowledgeSearchInput) -> ToolResult:
        from app.tools.extract import keywords

        query = " OR ".join(keywords(args.query, limit=8)) or args.query
        hits = await search_documents(ctx.session, ctx.user_id, query, limit=args.limit)
        if not hits:
            return ToolResult(text="The knowledge base has no documents on this topic.")
        lines = [f"Knowledge base matches ({len(hits)}):"]
        for i, hit in enumerate(hits, 1):
            d = hit.document
            demo = " [demo content]" if d.is_demo else ""
            lines.append(
                f"\n[K{i}] {d.title} ({d.source_kind}, {d.created_at:%Y-%m-%d}){demo}\n"
                + (f"Source: {d.source_url}\n" if d.source_url else "")
                + f"Excerpt: {' '.join(hit.snippet.split())}"
            )
        # Saved documents may hold copied web content, so they stay untrusted.
        return ToolResult(text="\n".join(lines), data={"count": len(hits)})


class KnowledgeSaveInput(BaseModel):
    title: str = Field(min_length=1, max_length=2000)
    content: str = Field(min_length=1, max_length=MAX_DOCUMENT_CHARS)
    source_kind: Literal["note", "paper", "web", "run_output"] = "run_output"
    source_url: str | None = Field(default=None, max_length=1000)
    tags: list[str] = Field(default_factory=list, max_length=20)


class KnowledgeSave(Tool):
    name = "kb.save"
    description = "Save a document (for example a finished report) to the user's knowledge base."
    permission = Permission.write
    input_model = KnowledgeSaveInput
    output_description = "Confirmation with the document id"
    rate_limit_per_minute = 30

    async def run(self, ctx: ToolContext, args: KnowledgeSaveInput) -> ToolResult:
        title = " ".join(args.title.split())
        doc = KnowledgeDocument(
            owner_id=ctx.user_id,
            title=title[:297] + "..." if len(title) > 300 else title,
            source_kind=args.source_kind,
            source_url=args.source_url,
            content=args.content,
            tags=[t[:40] for t in args.tags],
            run_id=ctx.run_id,
            is_demo=is_demo(args.content),
        )
        ctx.session.add(doc)
        await ctx.session.flush()
        demo = " It is marked as demo content." if doc.is_demo else ""
        return ToolResult(
            text=f"Saved '{doc.title}' to the knowledge base (document {doc.id}).{demo}",
            data={"document_id": str(doc.id)},
            untrusted=False,
        )


# ---------------------------------------------------------------- job tracker


class JobsSaveInput(BaseModel):
    search: str = Field(max_length=500_000, description="Output of jobs.search")
    shortlist: str = Field(default="", max_length=200_000)
    resume: str = Field(default="", max_length=200_000)
    cover_letter: str = Field(default="", max_length=200_000)
    max_unranked: int = Field(default=10, ge=0, le=40)


class JobsSavePack(Tool):
    name = "jobs.save_pack"
    description = (
        "Save a job search and its shortlist to the application tracker, and attach the "
        "tailored resume and cover letter to the top pick. Postings are looked up by id in the "
        "search output, so nothing an agent made up is saved. Never submits anything."
    )
    permission = Permission.write
    input_model = JobsSaveInput
    output_description = "Summary of what was saved"

    async def run(self, ctx: ToolContext, args: JobsSaveInput) -> ToolResult:
        jobs = index_by_id(extract_records(args.search))
        if not jobs:
            raise ToolError("The job search output has no postings to save")
        demo = is_demo(args.shortlist, args.resume, args.cover_letter)
        picks: list[tuple[dict, int | None, str]] = []
        ignored: list[str] = []
        for rec in extract_records(args.shortlist):
            jid = clean_id(rec.get("id"))
            if jid not in jobs:
                ignored.append(jid or "(no id)")
                continue
            notes = str(rec.get("reasons") or rec.get("why") or "")[:3000]
            gaps = str(rec.get("gaps") or "")[:2000]
            if gaps:
                notes = f"{notes}\nGaps: {gaps}".strip()
            picks.append((jobs[jid], as_score(rec.get("fit_score", rec.get("score"))), notes))
        status = ApplicationStatus.shortlisted
        if not picks:
            # No machine-readable shortlist (for example demo output): keep the raw search.
            picks = [(j, None, "") for j in list(jobs.values())[: args.max_unranked]]
            status = ApplicationStatus.found
        saved: list[JobApplication] = []
        for job, score, notes in picks:
            app = await self._upsert(ctx, job)
            app.status = _advance(app.status, status)
            if score is not None:
                app.fit_score = score
            if notes:
                app.fit_notes = notes
            app.run_id = ctx.run_id
            app.is_demo = app.is_demo or demo
            saved.append(app)
        top = None
        if status == ApplicationStatus.shortlisted and (args.resume or args.cover_letter):
            top = saved[0]
            top.resume_draft = args.resume
            top.cover_letter_draft = args.cover_letter
            top.status = _advance(top.status, ApplicationStatus.prepared)
        await ctx.session.flush()

        lines = [f"Saved {len(saved)} postings to the application tracker as {status.value}."]
        if top:
            lines.append(
                f"Drafts for '{top.title}' at {top.company or 'unknown company'} are attached "
                "and it is marked prepared. Nothing was submitted: applying is up to you."
            )
        if ignored:
            lines.append(
                "Ignored shortlist entries that are not in the search results: "
                + ", ".join(ignored[:10])
            )
        if demo:
            lines.append("These rows are marked as demo content because a demo model wrote them.")
        for app in saved:
            score = f" (fit {app.fit_score})" if app.fit_score is not None else ""
            lines.append(f"- {app.title} at {app.company or 'unknown'}{score}: {app.url or ''}")
        if top:
            lines.append("\n## Tailored resume\n" + (args.resume or "(none)"))
            lines.append("\n## Cover letter\n" + (args.cover_letter or "(none)"))
        return ToolResult(
            text="\n".join(lines),
            data={"saved": len(saved), "prepared_id": str(top.id) if top else None},
            untrusted=False,
        )

    async def _upsert(self, ctx: ToolContext, job: dict) -> JobApplication:
        key = str(job.get("url") or f"{job.get('source')}:{job.get('external_id')}")[:600]
        app = (
            await ctx.session.execute(
                select(JobApplication).where(
                    JobApplication.owner_id == ctx.user_id, JobApplication.job_key == key
                )
            )
        ).scalar_one_or_none()
        if app is None:
            app = JobApplication(
                owner_id=ctx.user_id,
                job_key=key,
                title=str(job.get("title") or "Untitled")[:300],
                company=str(job.get("company") or "")[:300],
                location=str(job.get("location") or "")[:300],
                url=str(job.get("url") or "")[:1000] or None,
                source=str(job.get("source") or "search")[:60],
                status=ApplicationStatus.found,
            )
            ctx.session.add(app)
            await ctx.session.flush()
        return app


# ---------------------------------------------------------------- research contacts


class ContactsSaveInput(BaseModel):
    authors: str = Field(max_length=500_000, description="Output of scholar.search_authors")
    shortlist: str = Field(default="", max_length=200_000)
    outreach: str = Field(default="", max_length=200_000)
    max_unranked: int = Field(default=10, ge=0, le=40)


class ContactsSave(Tool):
    name = "contacts.save"
    description = (
        "Save shortlisted researchers to the research contacts tracker and their outreach email "
        "drafts to the outbox. Researchers are looked up by id in the search output. Drafts "
        "have no email address until the user adds one; nothing is sent."
    )
    permission = Permission.write
    input_model = ContactsSaveInput
    output_description = "Summary of what was saved"

    async def run(self, ctx: ToolContext, args: ContactsSaveInput) -> ToolResult:
        people = index_by_id(extract_records(args.authors))
        if not people:
            raise ToolError("The researcher search output has no researchers to save")
        demo = is_demo(args.shortlist, args.outreach)
        picks: list[tuple[dict, int | None, str, list]] = []
        ignored: list[str] = []
        for rec in extract_records(args.shortlist):
            aid = clean_id(rec.get("id"))
            if aid not in people:
                ignored.append(aid or "(no id)")
                continue
            topics = [str(t)[:80] for t in (rec.get("topics") or [])][:10]
            reasons = str(rec.get("reasons") or rec.get("why") or "")[:3000]
            picks.append((people[aid], as_score(rec.get("fit_score")), reasons, topics))
        status = ContactStatus.shortlisted
        if not picks:
            picks = [(p, None, "", []) for p in list(people.values())[: args.max_unranked]]
            status = ContactStatus.found
        by_id: dict[str, ResearchContact] = {}
        for person, score, reasons, topics in picks:
            contact = await self._upsert(ctx, person)
            if contact.status in (ContactStatus.found, ContactStatus.shortlisted):
                contact.status = status
            if score is not None:
                contact.fit_score = score
            if reasons:
                contact.notes = reasons
            if topics:
                contact.topics = topics
            contact.evidence = "\n".join(person.get("papers") or [])[:5000]
            contact.run_id = ctx.run_id
            contact.is_demo = contact.is_demo or demo
            by_id[clean_id(person["id"])] = contact

        drafts = 0
        for rec in extract_records(args.outreach):
            contact = by_id.get(clean_id(rec.get("id")))
            body = str(rec.get("body") or "").strip()
            if contact is None or not body:
                continue
            ctx.session.add(
                OutboxMessage(
                    owner_id=ctx.user_id,
                    purpose="professor_outreach",
                    to_name=contact.name,
                    subject=str(rec.get("subject") or "")[:300],
                    body=body[:20_000],
                    contact_id=contact.id,
                    run_id=ctx.run_id,
                    is_demo=demo,
                )
            )
            drafts += 1
        await ctx.session.flush()
        lines = [
            f"Saved {len(by_id)} researchers to research contacts as {status.value}.",
            f"Saved {drafts} outreach drafts to the outbox. They have no email address yet and "
            "nothing was sent.",
        ]
        if ignored:
            lines.append(
                "Ignored shortlist entries that are not in the search results: "
                + ", ".join(ignored[:10])
            )
        if demo:
            lines.append("These rows are marked as demo content because a demo model wrote them.")
        for c in by_id.values():
            score = f" (fit {c.fit_score})" if c.fit_score is not None else ""
            lines.append(f"- {c.name}, {c.institution or 'institution unknown'}{score}")
        return ToolResult(
            text="\n".join(lines), data={"contacts": len(by_id), "drafts": drafts}, untrusted=False
        )

    async def _upsert(self, ctx: ToolContext, person: dict) -> ResearchContact:
        key = str(person.get("openalex_id") or f"{person.get('name')}|{person.get('institution')}")
        key = key[:300]
        contact = (
            await ctx.session.execute(
                select(ResearchContact).where(
                    ResearchContact.owner_id == ctx.user_id, ResearchContact.contact_key == key
                )
            )
        ).scalar_one_or_none()
        if contact is None:
            contact = ResearchContact(
                owner_id=ctx.user_id,
                contact_key=key,
                name=str(person.get("name") or "Unknown")[:200],
                institution=str(person.get("institution") or "")[:300],
                openalex_id=str(person.get("openalex_id") or "")[:100] or None,
                profile_url=str(person.get("url") or "")[:1000] or None,
                status=ContactStatus.found,
            )
            ctx.session.add(contact)
            await ctx.session.flush()
        return contact


# ---------------------------------------------------------------- outbox


class EmailDraftInput(BaseModel):
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=20_000)
    to_address: EmailStr | None = None
    to_name: str = Field(default="", max_length=200)
    purpose: Literal["job_application", "professor_outreach", "general"] = "general"


class EmailDraft(Tool):
    name = "email.draft"
    description = "Save an email draft to the TraceForge outbox. Nothing is sent."
    permission = Permission.write
    input_model = EmailDraftInput
    output_description = "Confirmation with the draft id"

    async def run(self, ctx: ToolContext, args: EmailDraftInput) -> ToolResult:
        message = OutboxMessage(
            owner_id=ctx.user_id,
            purpose=args.purpose,
            to_address=str(args.to_address or ""),
            to_name=args.to_name,
            subject=args.subject,
            body=args.body,
            run_id=ctx.run_id,
            is_demo=is_demo(args.body),
        )
        ctx.session.add(message)
        await ctx.session.flush()
        return ToolResult(
            text=f"Saved the draft '{args.subject}' to the outbox (draft {message.id}). "
            "Nothing was sent.",
            data={"outbox_id": str(message.id)},
            untrusted=False,
        )
