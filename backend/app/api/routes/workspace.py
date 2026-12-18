"""Phase 4 workspace API: profile, knowledge base, application tracker, contacts, outbox."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep
from app.models import (
    ApplicationStatus,
    CandidateProfile,
    JobApplication,
    KnowledgeDocument,
    OutboxMessage,
    OutboxStatus,
    ResearchContact,
)
from app.schemas.workspace import (
    ApplicationIn,
    ApplicationOut,
    ApplicationUpdate,
    ContactOut,
    ContactUpdate,
    DocumentIn,
    DocumentOut,
    DocumentSummary,
    DocumentUpdate,
    OutboxList,
    OutboxOut,
    OutboxUpdate,
    ProfileIn,
    ProfileOut,
)
from app.security.audit import audit
from app.tools.registry import get_registry
from app.workspace.knowledge import search_documents
from app.workspace.profile import get_profile, is_filled

router = APIRouter(tags=["workspace"])


# ---------------------------------------------------------------- profile


def _profile_out(profile: CandidateProfile | None) -> ProfileOut:
    if profile is None:
        out = ProfileOut()
    else:
        out = ProfileOut.model_validate(profile)
    out.complete_for = {
        "job-application-prep": any(is_filled(profile, f) for f in ("resume_text", "experience")),
        "phd-professor-discovery": any(
            is_filled(profile, f) for f in ("research_interests", "education", "summary")
        ),
    }
    return out


@router.get("/profile", response_model=ProfileOut)
async def read_profile(user: CurrentUser, session: SessionDep) -> ProfileOut:
    return _profile_out(await get_profile(session, user.id))


@router.put("/profile", response_model=ProfileOut)
async def save_profile(body: ProfileIn, user: CurrentUser, session: SessionDep) -> ProfileOut:
    profile = await get_profile(session, user.id)
    if profile is None:
        profile = CandidateProfile(user_id=user.id)
        session.add(profile)
    data = body.model_dump()
    for key, value in data.items():
        setattr(profile, key, value)
    await session.commit()
    await session.refresh(profile)
    return _profile_out(profile)


# ---------------------------------------------------------------- knowledge base


async def _owned_document(session, user, doc_id: uuid.UUID) -> KnowledgeDocument:
    doc = await session.get(KnowledgeDocument, doc_id)
    if doc is None or doc.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


@router.get("/knowledge", response_model=list[DocumentSummary])
async def list_documents(
    user: CurrentUser,
    session: SessionDep,
    q: str | None = Query(default=None, max_length=500),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[DocumentSummary]:
    if q and q.strip():
        hits = await search_documents(session, user.id, q, limit=limit)
        return [
            DocumentSummary(
                id=h.document.id,
                title=h.document.title,
                source_kind=h.document.source_kind,
                tags=h.document.tags,
                is_demo=h.document.is_demo,
                created_at=h.document.created_at,
                snippet=" ".join(h.snippet.split()),
                rank=h.rank,
            )
            for h in hits
        ]
    docs = (
        await session.execute(
            select(KnowledgeDocument)
            .where(KnowledgeDocument.owner_id == user.id)
            .order_by(KnowledgeDocument.created_at.desc())
            .limit(limit)
        )
    ).scalars()
    return [
        DocumentSummary(
            id=d.id,
            title=d.title,
            source_kind=d.source_kind,
            tags=d.tags,
            is_demo=d.is_demo,
            created_at=d.created_at,
            snippet=" ".join(d.content[:240].split()),
        )
        for d in docs
    ]


@router.post("/knowledge", response_model=DocumentOut, status_code=201)
async def create_document(
    body: DocumentIn, user: CurrentUser, session: SessionDep
) -> KnowledgeDocument:
    doc = KnowledgeDocument(owner_id=user.id, **body.model_dump())
    session.add(doc)
    await session.commit()
    await session.refresh(doc)
    return doc


@router.get("/knowledge/{doc_id}", response_model=DocumentOut)
async def get_document(
    doc_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> KnowledgeDocument:
    return await _owned_document(session, user, doc_id)


@router.patch("/knowledge/{doc_id}", response_model=DocumentOut)
async def update_document(
    doc_id: uuid.UUID, body: DocumentUpdate, user: CurrentUser, session: SessionDep
) -> KnowledgeDocument:
    doc = await _owned_document(session, user, doc_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(doc, key, value)
    await session.commit()
    await session.refresh(doc)
    return doc


@router.delete("/knowledge/{doc_id}", status_code=204)
async def delete_document(
    doc_id: uuid.UUID, user: CurrentUser, session: SessionDep, request: Request
) -> Response:
    doc = await _owned_document(session, user, doc_id)
    await session.delete(doc)
    audit(
        session,
        action="knowledge.deleted",
        user_id=user.id,
        request=request,
        target_type="knowledge_document",
        target_id=str(doc_id),
    )
    await session.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- applications


async def _owned_application(session, user, app_id: uuid.UUID) -> JobApplication:
    app = await session.get(JobApplication, app_id)
    if app is None or app.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Application not found")
    return app


@router.get("/applications", response_model=list[ApplicationOut])
async def list_applications(
    user: CurrentUser, session: SessionDep, status: ApplicationStatus | None = None
) -> list[JobApplication]:
    stmt = select(JobApplication).where(JobApplication.owner_id == user.id)
    if status:
        stmt = stmt.where(JobApplication.status == status)
    stmt = stmt.order_by(
        JobApplication.fit_score.desc().nulls_last(), JobApplication.updated_at.desc()
    )
    return list((await session.execute(stmt.limit(500))).scalars())


@router.post("/applications", response_model=ApplicationOut, status_code=201)
async def add_application(
    body: ApplicationIn, user: CurrentUser, session: SessionDep
) -> JobApplication:
    app = JobApplication(
        owner_id=user.id,
        job_key=(body.url or f"manual:{uuid.uuid4()}")[:600],
        source="manual",
        **body.model_dump(),
    )
    session.add(app)
    try:
        await session.commit()
    except Exception:
        await session.rollback()
        raise HTTPException(status_code=409, detail="That posting is already tracked") from None
    await session.refresh(app)
    return app


@router.patch("/applications/{app_id}", response_model=ApplicationOut)
async def update_application(
    app_id: uuid.UUID, body: ApplicationUpdate, user: CurrentUser, session: SessionDep
) -> JobApplication:
    app = await _owned_application(session, user, app_id)
    changes = body.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if value is not None:
            setattr(app, key, value)
    if changes.get("status") == ApplicationStatus.applied and app.applied_at is None:
        app.applied_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(app)
    return app


@router.delete("/applications/{app_id}", status_code=204)
async def delete_application(app_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await session.delete(await _owned_application(session, user, app_id))
    await session.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- research contacts


async def _owned_contact(session, user, contact_id: uuid.UUID) -> ResearchContact:
    contact = await session.get(ResearchContact, contact_id)
    if contact is None or contact.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Contact not found")
    return contact


@router.get("/research-contacts", response_model=list[ContactOut])
async def list_contacts(user: CurrentUser, session: SessionDep) -> list[ResearchContact]:
    stmt = (
        select(ResearchContact)
        .where(ResearchContact.owner_id == user.id)
        .order_by(ResearchContact.fit_score.desc().nulls_last(), ResearchContact.name)
        .limit(500)
    )
    return list((await session.execute(stmt)).scalars())


@router.patch("/research-contacts/{contact_id}", response_model=ContactOut)
async def update_contact(
    contact_id: uuid.UUID, body: ContactUpdate, user: CurrentUser, session: SessionDep
) -> ResearchContact:
    contact = await _owned_contact(session, user, contact_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(contact, key, value)
    await session.commit()
    await session.refresh(contact)
    return contact


@router.delete("/research-contacts/{contact_id}", status_code=204)
async def delete_contact(contact_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await session.delete(await _owned_contact(session, user, contact_id))
    await session.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- outbox


async def _owned_message(session, user, message_id: uuid.UUID) -> OutboxMessage:
    message = await session.get(OutboxMessage, message_id)
    if message is None or message.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Message not found")
    return message


@router.get("/outbox", response_model=OutboxList)
async def list_outbox(
    user: CurrentUser, session: SessionDep, status: OutboxStatus | None = None
) -> OutboxList:
    stmt = select(OutboxMessage).where(OutboxMessage.owner_id == user.id)
    if status:
        stmt = stmt.where(OutboxMessage.status == status)
    items = list(
        (await session.execute(stmt.order_by(OutboxMessage.created_at.desc()).limit(500)))
        .scalars()
        .all()
    )
    sender = get_registry().get("email.send")
    enabled = bool(sender and sender.enabled)
    note = (
        "Sending is switched on for this deployment. Every send still waits for your approval."
        if enabled
        else (sender.disabled_reason if sender else "Email sending isn't installed.")
    )
    return OutboxList(
        items=[OutboxOut.model_validate(m) for m in items],
        sending_enabled=enabled,
        sending_note=note or "",
    )


@router.patch("/outbox/{message_id}", response_model=OutboxOut)
async def update_message(
    message_id: uuid.UUID, body: OutboxUpdate, user: CurrentUser, session: SessionDep
) -> OutboxMessage:
    message = await _owned_message(session, user, message_id)
    if message.status not in (OutboxStatus.draft, OutboxStatus.failed):
        raise HTTPException(status_code=409, detail="Only drafts can be edited")
    for key, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(message, key, str(value))
    await session.commit()
    await session.refresh(message)
    return message


@router.post("/outbox/{message_id}/discard", response_model=OutboxOut)
async def discard_message(
    message_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> OutboxMessage:
    message = await _owned_message(session, user, message_id)
    if message.status == OutboxStatus.sent:
        raise HTTPException(status_code=409, detail="That message was already sent")
    message.status = OutboxStatus.discarded
    await session.commit()
    await session.refresh(message)
    return message


@router.delete("/outbox/{message_id}", status_code=204)
async def delete_message(message_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await session.delete(await _owned_message(session, user, message_id))
    await session.commit()
    return Response(status_code=204)
