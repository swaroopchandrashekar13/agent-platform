"""Phase 4 data: knowledge base, candidate profile, job tracker, research contacts, outbox.

Everything here belongs to one user and stays inside TraceForge. Nothing in these tables is
sent anywhere on its own: the outbox holds drafts, and sending needs the email.send tool, which
always asks for approval and is switched off unless the deployment turns it on.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models._common import Timestamps, UUIDPk

MAX_DOCUMENT_CHARS = 200_000


class KnowledgeDocument(UUIDPk, Timestamps, Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = (
        Index("ix_knowledge_owner_created", "owner_id", "created_at"),
        Index("ix_knowledge_search", "search_vector", postgresql_using="gin"),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    # note | paper | web | run_output
    source_kind: Mapped[str] = mapped_column(String(20), default="note", nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    tags: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="SET NULL"), nullable=True
    )
    # True when the text came from a demo (non-AI) model run.
    is_demo: Mapped[bool] = mapped_column(default=False, nullable=False)
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            "setweight(to_tsvector('english', coalesce(title, '')), 'A') || "
            "setweight(to_tsvector('english', coalesce(content, '')), 'B')",
            persisted=True,
        ),
        nullable=True,
    )


class CandidateProfile(UUIDPk, Timestamps, Base):
    """What the user says about themselves. Agents may only use what is written here."""

    __tablename__ = "candidate_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    full_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    headline: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    skills: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    experience: Mapped[str] = mapped_column(Text, default="", nullable=False)
    education: Mapped[str] = mapped_column(Text, default="", nullable=False)
    publications: Mapped[str] = mapped_column(Text, default="", nullable=False)
    resume_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    research_interests: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    # {"target_roles": [...], "locations": [...], "remote_only": bool, "notes": "..."}
    job_preferences: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class ApplicationStatus(enum.StrEnum):
    found = "found"
    shortlisted = "shortlisted"
    prepared = "prepared"  # tailored resume and cover letter drafted and approved
    applied = "applied"  # the user marks this after submitting it themselves
    interview = "interview"
    offer = "offer"
    rejected = "rejected"
    withdrawn = "withdrawn"


class JobApplication(UUIDPk, Timestamps, Base):
    __tablename__ = "job_applications"
    __table_args__ = (
        UniqueConstraint("owner_id", "job_key", name="uq_job_applications_owner_job"),
        Index("ix_job_applications_owner_status", "owner_id", "status"),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # Stable identity for de-duplication: the posting URL, or "source:external id".
    job_key: Mapped[str] = mapped_column(String(600), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    company: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    location: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    source: Mapped[str] = mapped_column(String(60), default="manual", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=ApplicationStatus.found, nullable=False)
    fit_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fit_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    resume_draft: Mapped[str] = mapped_column(Text, default="", nullable=False)
    cover_letter_draft: Mapped[str] = mapped_column(Text, default="", nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_demo: Mapped[bool] = mapped_column(default=False, nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="SET NULL"), nullable=True
    )
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ContactStatus(enum.StrEnum):
    found = "found"
    shortlisted = "shortlisted"
    contacted = "contacted"  # the user marks this after sending outreach themselves
    replied = "replied"
    declined = "declined"
    not_a_fit = "not_a_fit"


class ResearchContact(UUIDPk, Timestamps, Base):
    """A researcher found for PhD or collaboration outreach."""

    __tablename__ = "research_contacts"
    __table_args__ = (
        UniqueConstraint("owner_id", "contact_key", name="uq_research_contacts_owner_key"),
        Index("ix_research_contacts_owner_status", "owner_id", "status"),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    contact_key: Mapped[str] = mapped_column(String(300), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    institution: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    openalex_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    profile_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    topics: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    evidence: Mapped[str] = mapped_column(Text, default="", nullable=False)
    fit_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default=ContactStatus.found, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_demo: Mapped[bool] = mapped_column(default=False, nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="SET NULL"), nullable=True
    )


class OutboxStatus(enum.StrEnum):
    draft = "draft"
    queued = "queued"  # handed to email.send, waiting for approval
    sent = "sent"
    failed = "failed"
    discarded = "discarded"


class OutboxMessage(UUIDPk, Timestamps, Base):
    __tablename__ = "outbox_messages"
    __table_args__ = (Index("ix_outbox_owner_status", "owner_id", "status"),)

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # job_application | professor_outreach | general
    purpose: Mapped[str] = mapped_column(String(40), default="general", nullable=False)
    # Left empty unless the user typed it: agents never invent addresses.
    to_address: Mapped[str] = mapped_column(String(320), default="", nullable=False)
    to_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    subject: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=OutboxStatus.draft, nullable=False)
    is_demo: Mapped[bool] = mapped_column(default=False, nullable=False)
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("research_contacts.id", ondelete="SET NULL"), nullable=True
    )
    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("job_applications.id", ondelete="SET NULL"), nullable=True
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="SET NULL"), nullable=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
