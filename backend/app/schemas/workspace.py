"""Schemas for the Phase 4 workspace: profile, knowledge base, trackers and outbox."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models.workspace import MAX_DOCUMENT_CHARS, ApplicationStatus, ContactStatus


class JobPreferences(BaseModel):
    target_roles: list[str] = Field(default_factory=list, max_length=20)
    locations: list[str] = Field(default_factory=list, max_length=20)
    remote_only: bool = False
    notes: str = Field(default="", max_length=2000)


class ProfileIn(BaseModel):
    full_name: str = Field(default="", max_length=200)
    headline: str = Field(default="", max_length=300)
    summary: str = Field(default="", max_length=5000)
    skills: list[str] = Field(default_factory=list, max_length=100)
    experience: str = Field(default="", max_length=30_000)
    education: str = Field(default="", max_length=10_000)
    publications: str = Field(default="", max_length=20_000)
    resume_text: str = Field(default="", max_length=50_000)
    research_interests: list[str] = Field(default_factory=list, max_length=30)
    job_preferences: JobPreferences = Field(default_factory=JobPreferences)

    @field_validator("skills", "research_interests")
    @classmethod
    def _clean_list(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for item in v:
            item = " ".join(str(item).split())[:120]
            if item and item not in out:
                out.append(item)
        return out


class ProfileOut(ProfileIn):
    model_config = ConfigDict(from_attributes=True)
    updated_at: datetime | None = None
    complete_for: dict[str, bool] = Field(default_factory=dict)


class DocumentIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1, max_length=MAX_DOCUMENT_CHARS)
    source_kind: Literal["note", "paper", "web", "run_output"] = "note"
    source_url: str | None = Field(default=None, max_length=1000)
    tags: list[str] = Field(default_factory=list, max_length=20)


class DocumentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    content: str | None = Field(default=None, min_length=1, max_length=MAX_DOCUMENT_CHARS)
    tags: list[str] | None = Field(default=None, max_length=20)


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str
    source_kind: str
    source_url: str | None
    content: str
    tags: list[str]
    run_id: uuid.UUID | None
    is_demo: bool
    created_at: datetime
    updated_at: datetime


class DocumentSummary(BaseModel):
    id: uuid.UUID
    title: str
    source_kind: str
    tags: list[str]
    is_demo: bool
    created_at: datetime
    snippet: str
    rank: float | None = None


class ApplicationIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    company: str = Field(default="", max_length=300)
    location: str = Field(default="", max_length=300)
    url: str | None = Field(default=None, max_length=1000)
    notes: str = Field(default="", max_length=10_000)


class ApplicationUpdate(BaseModel):
    status: ApplicationStatus | None = None
    notes: str | None = Field(default=None, max_length=10_000)
    resume_draft: str | None = Field(default=None, max_length=200_000)
    cover_letter_draft: str | None = Field(default=None, max_length=200_000)


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str
    company: str
    location: str
    url: str | None
    source: str
    status: str
    fit_score: int | None
    fit_notes: str
    resume_draft: str
    cover_letter_draft: str
    notes: str
    is_demo: bool
    run_id: uuid.UUID | None
    applied_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ContactUpdate(BaseModel):
    status: ContactStatus | None = None
    notes: str | None = Field(default=None, max_length=10_000)


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    institution: str
    openalex_id: str | None
    profile_url: str | None
    topics: list[str]
    evidence: str
    fit_score: int | None
    status: str
    notes: str
    is_demo: bool
    run_id: uuid.UUID | None
    created_at: datetime


class OutboxUpdate(BaseModel):
    to_address: EmailStr | Literal[""] | None = None
    to_name: str | None = Field(default=None, max_length=200)
    subject: str | None = Field(default=None, max_length=300)
    body: str | None = Field(default=None, max_length=20_000)


class OutboxOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    purpose: str
    to_address: str
    to_name: str
    subject: str
    body: str
    status: str
    is_demo: bool
    contact_id: uuid.UUID | None
    application_id: uuid.UUID | None
    run_id: uuid.UUID | None
    sent_at: datetime | None
    error: str | None
    created_at: datetime
    updated_at: datetime


class OutboxList(BaseModel):
    items: list[OutboxOut]
    sending_enabled: bool
    sending_note: str
