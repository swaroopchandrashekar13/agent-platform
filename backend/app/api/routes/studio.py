"""The YouTube studio's four-channel dashboard, shown in the portal.

Two kinds of caller:
- the signed-in owner, through the Channels page (normal access token);
- the studio on the owner's laptop, through POST /studio/sync with its sync key. It sends a copy
  of its dashboard and collects the "Mark as uploaded" ticks made here. The portal never calls
  the laptop, so the laptop needs no open port and no tunnel.

The studio is the only place a tick is kept for good. Ticks wait here until the studio applies
them and says so. Nothing here reaches Creator OS or Fatal Flaws.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete, select

from app.api.deps import CurrentUser, SessionDep
from app.core.config import get_settings
from app.models import StudioLink, StudioTick, TickAction, TickStatus
from app.schemas.studio import (
    KeyOut,
    StudioOut,
    SyncIn,
    SyncOut,
    SyncTick,
    TickIn,
    TickOut,
    UndoIn,
)
from app.security.audit import audit
from app.studio import production as prod
from app.studio import snapshot as snap

router = APIRouter(tags=["studio"])

KEY_PREFIX = "tfs_"  # noqa: S105 - the visible prefix of a sync key, not a secret
STALE_AFTER = timedelta(minutes=15)
SYNC_EVERY_SECONDS = 60
KEEP_DONE_TICKS = 50
_bearer = HTTPBearer(auto_error=False)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


async def _link(session, user_id) -> StudioLink | None:
    return (
        await session.execute(select(StudioLink).where(StudioLink.owner_id == user_id))
    ).scalar_one_or_none()


async def _ticks(session, user_id) -> list[StudioTick]:
    pending = (
        (
            await session.execute(
                select(StudioTick)
                .where(StudioTick.owner_id == user_id, StudioTick.status == TickStatus.pending)
                .order_by(StudioTick.requested_at)
            )
        )
        .scalars()
        .all()
    )
    done = (
        (
            await session.execute(
                select(StudioTick)
                .where(StudioTick.owner_id == user_id, StudioTick.status != TickStatus.pending)
                .order_by(StudioTick.requested_at.desc())
                .limit(20)
            )
        )
        .scalars()
        .all()
    )
    return [*pending, *done]


# ---------------------------------------------------------------- the owner, in the portal


@router.get("/studio", response_model=StudioOut)
async def studio_dashboard(user: CurrentUser, session: SessionDep):
    """The latest dashboard the studio sent, and the ticks on their way to it."""
    link = await _link(session, user.id)
    out = StudioOut(
        connected=link is not None, stale_after_minutes=int(STALE_AFTER.total_seconds() // 60)
    )
    if link is None:
        return out
    out.production = prod.read(link, _now())
    out.key_hint = link.key_hint
    out.last_sync_at = link.last_sync_at
    out.snapshot_at = link.snapshot_at
    out.stale = link.last_sync_at is None or _now() - link.last_sync_at > STALE_AFTER
    out.dashboard = snap.for_page(link.snapshot) if link.snapshot else None
    out.ticks = [TickOut.model_validate(t) for t in await _ticks(session, user.id)]
    return out


@router.post("/studio/production")
async def production_command(
    body: prod.Command, user: CurrentUser, session: SessionDep, request: Request
):
    link = (
        await session.execute(
            select(StudioLink).where(StudioLink.owner_id == user.id).with_for_update()
        )
    ).scalar_one_or_none()
    if link is None:
        raise HTTPException(status_code=409, detail="Connect your laptop first.")
    state = prod.command(link, body, _now())
    audit(
        session,
        action="studio.production." + body.action,
        user_id=user.id,
        request=request,
        target_type="studio_link",
        detail={
            "job": str(body.id),
            "package": body.key,
            "digest": body.digest,
            "made_for_kids": body.made_for_kids,
            "altered_content": body.altered_content,
        },
    )
    await session.commit()
    return state


@router.post("/studio/key", response_model=KeyOut, status_code=201)
async def make_key(user: CurrentUser, session: SessionDep, request: Request):
    """Makes the studio's sync key, replacing any earlier one. It is shown this once."""
    key = KEY_PREFIX + secrets.token_urlsafe(32)
    link = await _link(session, user.id)
    replaced = link is not None
    if link is None:
        link = StudioLink(owner_id=user.id, key_hash=_hash(key), key_hint=key[-4:])
        session.add(link)
    else:
        link.key_hash, link.key_hint = _hash(key), key[-4:]
    audit(
        session,
        action="studio.key_created",
        user_id=user.id,
        request=request,
        target_type="studio_link",
        detail={"replaced_earlier_key": replaced},
    )
    await session.commit()
    return KeyOut(key=key, key_hint=key[-4:], portal_url=get_settings().frontend_base_url)


@router.delete("/studio/key", status_code=204)
async def remove_key(user: CurrentUser, session: SessionDep, request: Request):
    """Disconnects the studio: its key stops working and the copy of its dashboard is deleted.
    Ticks that hadn't reached it are deleted too; nothing changes in the studio itself."""
    link = await _link(session, user.id)
    if link is None:
        raise HTTPException(status_code=404, detail="No studio is connected")
    await session.delete(link)
    await session.execute(
        delete(StudioTick).where(
            StudioTick.owner_id == user.id, StudioTick.status == TickStatus.pending
        )
    )
    audit(
        session,
        action="studio.disconnected",
        user_id=user.id,
        request=request,
        target_type="studio_link",
    )
    await session.commit()
    return Response(status_code=204)


def _find(link: StudioLink | None, key: str) -> dict:
    if link is None or not link.snapshot:
        raise HTTPException(status_code=409, detail="The studio hasn't sent its dashboard yet")
    for v in link.snapshot.get("videos", []):
        if v["key"] == key:
            return v
    raise HTTPException(status_code=404, detail="That video isn't on the studio's latest dashboard")


async def _queue(session, user, video: dict, action: TickAction, **fields) -> StudioTick:
    # One tick per video at a time: a newer one replaces one still waiting.
    await session.execute(
        delete(StudioTick).where(
            StudioTick.owner_id == user.id,
            StudioTick.key == video["key"],
            StudioTick.status == TickStatus.pending,
        )
    )
    tick = StudioTick(
        owner_id=user.id,
        action=action,
        key=video["key"],
        channel=video["channel"],
        title=video["title"][:300],
        status=TickStatus.pending,
        **fields,
    )
    session.add(tick)
    return tick


@router.post("/studio/ticks", response_model=TickOut, status_code=201)
async def mark_uploaded(body: TickIn, user: CurrentUser, session: SessionDep, request: Request):
    """ "Mark as uploaded" for a video uploaded by hand, with its links if pasted. The studio
    records it on its next sync."""
    if not snap.TICKABLE.match(body.key):
        raise HTTPException(status_code=422, detail="That video can't be marked as uploaded")
    video = _find(await _link(session, user.id), body.key)
    if video["state"] != "upload" and not video["ticked"]:
        raise HTTPException(
            status_code=409, detail="Only a finished video waiting to be uploaded can be marked"
        )
    try:
        video_id, short_id = snap.video_id(body.video), snap.video_id(body.short)
    except snap.BadLink as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    tick = await _queue(
        session,
        user,
        video,
        TickAction.mark,
        video_id=video_id,
        short_id=short_id,
        privacy=body.privacy,
    )
    audit(
        session,
        action="studio.tick_queued",
        user_id=user.id,
        request=request,
        target_type="studio_video",
        target_id=video["key"],
        detail={"action": "mark", "privacy": body.privacy},
    )
    await session.commit()
    await session.refresh(tick)
    return tick


@router.post("/studio/ticks/undo", response_model=TickOut, status_code=201)
async def undo_tick(body: UndoIn, user: CurrentUser, session: SessionDep, request: Request):
    """ "It isn't uploaded after all": the video goes back on the To upload list."""
    video = _find(await _link(session, user.id), body.key)
    if not video["ticked"]:
        raise HTTPException(status_code=409, detail="That video wasn't marked as uploaded")
    tick = await _queue(session, user, video, TickAction.undo)
    audit(
        session,
        action="studio.tick_queued",
        user_id=user.id,
        request=request,
        target_type="studio_video",
        target_id=video["key"],
        detail={"action": "undo"},
    )
    await session.commit()
    await session.refresh(tick)
    return tick


@router.delete("/studio/ticks/{tick_id}", status_code=204)
async def cancel_tick(tick_id: uuid.UUID, user: CurrentUser, session: SessionDep):
    """Takes back a tick that hasn't reached the studio yet."""
    tick = (
        await session.execute(
            select(StudioTick).where(StudioTick.owner_id == user.id, StudioTick.id == tick_id)
        )
    ).scalar_one_or_none()
    if tick is None or tick.status != TickStatus.pending:
        raise HTTPException(status_code=409, detail="That tick has already reached the studio")
    tick.status, tick.done_at = TickStatus.cancelled, _now()
    await session.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- the studio, on the laptop


async def studio_by_key(
    session: SessionDep,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> StudioLink:
    refused = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="This sync key isn't one the portal knows. Make a new one on the Channels page.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if creds is None or not creds.credentials.startswith(KEY_PREFIX):
        raise refused
    link = (
        await session.execute(
            select(StudioLink)
            .where(StudioLink.key_hash == _hash(creds.credentials))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if link is None:
        raise refused
    return link


@router.post("/studio/sync", response_model=SyncOut, response_model_exclude_unset=True)
async def studio_sync(
    body: SyncIn, session: SessionDep, link: Annotated[StudioLink, Depends(studio_by_key)]
):
    """Called by the studio about once a minute. Takes its dashboard (when it changed) and the
    results of the ticks it applied; answers with the ticks still waiting for it."""
    now = _now()
    if body.snapshot is not None:
        try:
            link.snapshot = snap.clean(body.snapshot)
        except snap.BadSnapshot as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        link.snapshot_at = now
    link.last_sync_at = now
    link.studio_version = (body.version or "")[:40] or None
    if body.results:
        ids = [r.id for r in body.results]
        ticks = {
            t.id: t
            for t in (
                await session.execute(
                    select(StudioTick).where(
                        StudioTick.owner_id == link.owner_id,
                        StudioTick.id.in_(ids),
                        StudioTick.status == TickStatus.pending,
                    )
                )
            )
            .scalars()
            .all()
        }
        for r in body.results:
            tick = ticks.get(r.id)
            if tick is None:
                continue
            tick.status = TickStatus.applied if r.ok else TickStatus.failed
            tick.error = None if r.ok else (r.error or "The studio refused it")[:500]
            tick.done_at = now
    await session.flush()
    await _prune(session, link.owner_id)
    pending = (
        (
            await session.execute(
                select(StudioTick)
                .where(
                    StudioTick.owner_id == link.owner_id, StudioTick.status == TickStatus.pending
                )
                .order_by(StudioTick.requested_at)
                .limit(100)
            )
        )
        .scalars()
        .all()
    )
    commands = prod.reconcile(link, body.production, now) if body.production is not None else None
    await session.commit()
    return SyncOut(
        **({"production": commands} if commands is not None else {}),
        ticks=[
            SyncTick(
                id=t.id,
                action=t.action,
                key=t.key,
                channel=t.channel,
                title=t.title,
                video=t.video_id,
                short=t.short_id,
                privacy=t.privacy,
            )
            for t in pending
        ],
        every_seconds=15 if commands and commands["jobs"] else SYNC_EVERY_SECONDS,
    )


async def _prune(session, owner_id) -> None:
    """Keeps the latest finished ticks, so the table stays small."""
    keep = (
        select(StudioTick.id)
        .where(StudioTick.owner_id == owner_id, StudioTick.status != TickStatus.pending)
        .order_by(StudioTick.requested_at.desc())
        .limit(KEEP_DONE_TICKS)
    )
    await session.execute(
        delete(StudioTick).where(
            StudioTick.owner_id == owner_id,
            StudioTick.status != TickStatus.pending,
            StudioTick.id.not_in(keep),
        )
    )
