"""Phase 5 API: videos made by the pipeline, their files, publishing, the YouTube connection
and video statistics."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import jwt
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep
from app.core.config import get_settings
from app.core.logging import get_logger
from app.media import produce
from app.media.storage import MediaError, remove_video_files, resolve
from app.models import (
    OPEN_RUN_STATUSES,
    AssetKind,
    MediaAsset,
    RunStatus,
    Secret,
    VideoProject,
    VideoStats,
    VideoStatus,
    Workflow,
    WorkflowRun,
    YouTubeConnection,
)
from app.orchestrator.definition import WorkflowDefinition
from app.orchestrator.service import WorkflowError, enqueue_run, install_workflow_template
from app.schemas.media import (
    AssetOut,
    ConnectOut,
    PublishIn,
    PublishOut,
    StatsOut,
    VideoOut,
    VideoSummaryOut,
    VideoUpdate,
    YouTubeStatus,
)
from app.security.audit import audit
from app.security.vault import VaultUnavailable, delete_secret, read_secret, store_secret
from app.tools.registry import get_registry
from app.youtube import client as yt
from app.youtube.service import (
    API_KEY_SECRET,
    TOKEN_SECRET,
    access_token_for,
    get_connection,
    make_state,
    read_state,
)

log = get_logger(__name__)
router = APIRouter(tags=["videos"])

MEDIA_TOKEN_TYPE = "media"  # noqa: S105 - a JWT "typ" label, not a secret
MEDIA_LINK_MINUTES = 60
EDITABLE = (
    VideoStatus.draft,
    VideoStatus.scripted,
    VideoStatus.voiced,
    VideoStatus.rendered,
    VideoStatus.ready,
    VideoStatus.failed,
)


# ---------------------------------------------------------------- media links


def media_url(asset: MediaAsset) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": str(asset.owner_id),
            "aid": str(asset.id),
            "typ": MEDIA_TOKEN_TYPE,
            "iat": now,
            "exp": now + timedelta(minutes=MEDIA_LINK_MINUTES),
        },
        s.resolved_jwt_secret(),
        algorithm=s.jwt_algorithm,
    )
    return f"/api/media/files/{asset.id}?token={token}"


@router.get("/media/files/{asset_id}", include_in_schema=False)
async def media_file(asset_id: uuid.UUID, session: SessionDep, token: str = Query(...)):
    """Serves a file to whoever holds a fresh signed link from the owner's video page."""
    s = get_settings()
    try:
        claims = jwt.decode(
            token, s.resolved_jwt_secret(), algorithms=[s.jwt_algorithm],
            options={"require": ["sub", "exp", "aid"]},
        )  # fmt: skip
    except jwt.PyJWTError:
        raise HTTPException(status_code=403, detail="This media link has expired") from None
    if claims.get("typ") != MEDIA_TOKEN_TYPE or claims.get("aid") != str(asset_id):
        raise HTTPException(status_code=403, detail="This media link isn't valid")
    asset = await session.get(MediaAsset, asset_id)
    if asset is None or str(asset.owner_id) != claims["sub"]:
        raise HTTPException(status_code=404, detail="File not found")
    try:
        path = resolve(asset.path)
    except MediaError:
        raise HTTPException(status_code=404, detail="File not found") from None
    if not path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(
        path,
        media_type=asset.mime_type,
        filename=f"{asset.kind}{path.suffix}",
        content_disposition_type="inline",
        headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"},
    )


# ---------------------------------------------------------------- videos


def _youtube_url(video: VideoProject) -> str | None:
    return f"https://youtu.be/{video.youtube_video_id}" if video.youtube_video_id else None


async def _owned_video(session, user, video_id: uuid.UUID) -> VideoProject:
    video = await session.get(VideoProject, video_id)
    if video is None or video.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Video not found")
    return video


async def _reconcile(session, video: VideoProject) -> None:
    """A publish run that ended without uploading puts the video back to 'ready'."""
    if video.status != VideoStatus.publish_requested or video.publish_run_id is None:
        return
    run = await session.get(WorkflowRun, video.publish_run_id)
    if run is None or run.status not in OPEN_RUN_STATUSES:
        if not video.youtube_video_id:
            video.status = VideoStatus.ready
            if run is not None and run.status != RunStatus.succeeded:
                video.error = run.error or "The upload was not approved or didn't finish."


async def _latest_stats(session, video_ids: list[uuid.UUID]) -> dict[uuid.UUID, VideoStats]:
    if not video_ids:
        return {}
    rows = (
        await session.execute(
            select(VideoStats)
            .where(VideoStats.video_id.in_(video_ids))
            .order_by(VideoStats.captured_at.desc())
        )
    ).scalars()
    latest: dict[uuid.UUID, VideoStats] = {}
    for row in rows:
        latest.setdefault(row.video_id, row)
    return latest


@router.get("/videos", response_model=list[VideoSummaryOut])
async def list_videos(user: CurrentUser, session: SessionDep) -> list[VideoSummaryOut]:
    videos = list(
        (
            await session.execute(
                select(VideoProject)
                .where(VideoProject.owner_id == user.id)
                .order_by(VideoProject.created_at.desc())
                .limit(200)
            )
        ).scalars()
    )
    for video in videos:
        await _reconcile(session, video)
    ids = [v.id for v in videos]
    thumbs = {
        a.video_id: a
        for a in (
            await session.execute(
                select(MediaAsset).where(
                    MediaAsset.video_id.in_(ids), MediaAsset.kind == AssetKind.thumbnail
                )
            )
        ).scalars()
    } if ids else {}  # fmt: skip
    stats = await _latest_stats(session, ids)
    await session.commit()
    out = []
    for v in videos:
        item = VideoSummaryOut.model_validate(v)
        item.youtube_url = _youtube_url(v)
        item.thumbnail_url = media_url(thumbs[v.id]) if v.id in thumbs else ""
        if v.id in stats:
            item.latest_stats = StatsOut.model_validate(stats[v.id])
        out.append(item)
    return out


async def _video_out(session, video: VideoProject) -> VideoOut:
    assets = (
        (
            await session.execute(
                select(MediaAsset).where(MediaAsset.video_id == video.id).order_by(MediaAsset.kind)
            )
        )
        .scalars()
        .all()
    )
    stats = (
        (
            await session.execute(
                select(VideoStats)
                .where(VideoStats.video_id == video.id)
                .order_by(VideoStats.captured_at.desc())
                .limit(90)
            )
        )
        .scalars()
        .all()
    )
    out = VideoOut.model_validate(video)
    out.youtube_url = _youtube_url(video)
    out.assets = []
    for a in assets:
        item = AssetOut.model_validate(a)
        item.url = media_url(a)
        out.assets.append(item)
        if a.kind == AssetKind.thumbnail:
            out.thumbnail_url = item.url
    out.stats = [StatsOut.model_validate(s) for s in reversed(stats)]
    out.latest_stats = out.stats[-1] if out.stats else None
    return out


@router.get("/videos/{video_id}", response_model=VideoOut)
async def get_video(video_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> VideoOut:
    video = await _owned_video(session, user, video_id)
    await _reconcile(session, video)
    await session.commit()
    return await _video_out(session, video)


@router.patch("/videos/{video_id}", response_model=VideoOut)
async def update_video(
    video_id: uuid.UUID, body: VideoUpdate, user: CurrentUser, session: SessionDep
) -> VideoOut:
    video = await _owned_video(session, user, video_id)
    await _reconcile(session, video)
    if video.status not in EDITABLE:
        raise HTTPException(
            status_code=409,
            detail="This video is published or waiting for upload approval; change it on YouTube "
            "or reject the pending upload first.",
        )
    data = body.model_dump(exclude_unset=True)
    if "tags" in data:
        data["tags"] = [t.strip()[:30] for t in data["tags"] or [] if t.strip()]
    for key, value in data.items():
        setattr(video, key, value)
    await session.commit()
    await session.refresh(video)
    return await _video_out(session, video)


@router.delete("/videos/{video_id}", status_code=204)
async def delete_video(
    video_id: uuid.UUID, request: Request, user: CurrentUser, session: SessionDep
) -> Response:
    video = await _owned_video(session, user, video_id)
    if video.status == VideoStatus.publish_requested:
        raise HTTPException(status_code=409, detail="Reject the pending upload before deleting")
    audit(
        session,
        action="video.deleted",
        user_id=user.id,
        request=request,
        target_type="video",
        target_id=str(video.id),
        detail={"title": video.title, "youtube_video_id": video.youtube_video_id},
    )
    await session.delete(video)
    await session.commit()
    remove_video_files(user.id, video_id)
    return Response(status_code=204)


async def _publish_workflow(session, user_id: uuid.UUID) -> Workflow:
    wf = (
        (
            await session.execute(
                select(Workflow)
                .where(Workflow.owner_id == user_id, Workflow.source == "template:youtube-publish")
                .order_by(Workflow.created_at.desc())
            )
        )
        .scalars()
        .first()
    )
    return wf or await install_workflow_template(session, user_id, "youtube-publish")


@router.post("/videos/{video_id}/publish", response_model=PublishOut, status_code=202)
async def publish_video(
    video_id: uuid.UUID, body: PublishIn, user: CurrentUser, session: SessionDep
) -> PublishOut:
    """Queues an upload that stops for the user's approval of the exact metadata."""
    video = await _owned_video(session, user, video_id)
    await _reconcile(session, video)
    tool = get_registry().get("youtube.publish")
    if tool is None or not tool.enabled:
        raise HTTPException(
            status_code=409,
            detail=(tool.disabled_reason if tool else None) or "Publishing is switched off",
        )
    if video.status == VideoStatus.publish_requested:
        raise HTTPException(status_code=409, detail="An upload is already waiting for approval")
    if video.status == VideoStatus.published:
        raise HTTPException(status_code=409, detail="This video is already on YouTube")
    has_file = (
        await session.execute(
            select(MediaAsset.id).where(
                MediaAsset.video_id == video.id, MediaAsset.kind == AssetKind.video
            )
        )
    ).first()
    if not has_file:
        raise HTTPException(status_code=409, detail="Render the video before publishing")
    if await get_connection(session, user.id) is None:
        raise HTTPException(status_code=409, detail="Connect your YouTube channel first")
    if body.publish_at is not None:
        when = body.publish_at if body.publish_at.tzinfo else body.publish_at.replace(tzinfo=UTC)
        if when <= datetime.now(UTC) + timedelta(minutes=15):
            raise HTTPException(
                status_code=422, detail="A scheduled time must be at least 15 minutes ahead"
            )
    try:
        wf = await _publish_workflow(session, user.id)
        run = await enqueue_run(session, wf, objective=f"Publish '{video.title}' to YouTube")
    except WorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from None
    definition = WorkflowDefinition.model_validate(run.definition).model_dump(mode="json")
    definition["steps"][0]["tool_args"] = {
        "video_id": str(video.id),
        "title": video.title or video.topic[:100],
        "description": video.description,
        "tags": video.tags,
        "category_id": video.category_id,
        "privacy": video.privacy,
        "made_for_kids": video.made_for_kids,
        "publish_at": body.publish_at.isoformat() if body.publish_at else None,
    }
    run.definition = WorkflowDefinition.model_validate(definition).model_dump(mode="json")
    video.publish_run_id = run.id
    video.status = VideoStatus.publish_requested
    video.error = None
    await session.commit()
    return PublishOut(
        run_id=run.id,
        status=run.status,
        message="The upload is queued and will wait for your approval on the Approvals page. "
        "Nothing is sent to YouTube until you approve it.",
    )


@router.post("/videos/{video_id}/stats/refresh", response_model=VideoOut)
async def refresh_stats(video_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> VideoOut:
    video = await _owned_video(session, user, video_id)
    if not video.youtube_video_id:
        raise HTTPException(status_code=409, detail="Only published videos have YouTube stats")
    client = yt.get_client()
    try:
        access = await access_token_for(session, user.id)
        numbers = (await client.statistics(access, [video.youtube_video_id])).get(
            video.youtube_video_id
        )
    except yt.YouTubeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    if numbers is None:
        raise HTTPException(status_code=404, detail="YouTube no longer has this video")
    row = VideoStats(
        owner_id=user.id,
        video_id=video.id,
        views=int(numbers.get("viewCount", 0) or 0),
        likes=int(numbers.get("likeCount", 0) or 0),
        comments=int(numbers.get("commentCount", 0) or 0),
    )
    # Analytics adds watch time; it lags a few days and needs its own scope, so it's optional.
    start = (video.published_at or datetime.now(UTC)).date()
    try:
        report = await client.analytics(access, video.youtube_video_id, start, date.today())
    except yt.YouTubeError as exc:
        log.info("youtube.analytics_unavailable", error=str(exc))
        report = None
    if report:
        row.watch_minutes = float(report.get("estimatedMinutesWatched") or 0)
        row.average_view_seconds = float(report.get("averageViewDuration") or 0)
        row.subscribers_gained = int(report.get("subscribersGained") or 0)
        row.source = "youtube_data_api+analytics"
    session.add(row)
    await session.commit()
    return await _video_out(session, video)


# ---------------------------------------------------------------- YouTube connection


@router.get("/youtube/status", response_model=YouTubeStatus)
async def youtube_status(user: CurrentUser, session: SessionDep) -> YouTubeStatus:
    conn = await get_connection(session, user.id)
    tool = get_registry().get("youtube.publish")
    key = (
        await session.execute(
            select(Secret.id).where(Secret.owner_id == user.id, Secret.name == API_KEY_SECRET)
        )
    ).first()
    return YouTubeStatus(
        oauth_configured=yt.oauth_configured(),
        publishing_enabled=bool(tool and tool.enabled),
        publishing_note=tool.disabled_reason if tool else None,
        connected=conn is not None,
        channel_id=conn.channel_id if conn else None,
        channel_title=conn.channel_title if conn else None,
        connected_at=conn.created_at if conn else None,
        last_error=conn.last_error if conn else None,
        api_key_saved=key is not None,
        voice_engines=produce.voice_engines(),
        voices=produce.VOICES,
    )


@router.post("/youtube/connect", response_model=ConnectOut)
async def youtube_connect(user: CurrentUser) -> ConnectOut:
    try:
        return ConnectOut(url=yt.authorization_url(make_state(user.id)))
    except yt.YouTubeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.get("/youtube/callback", include_in_schema=False)
async def youtube_callback(
    session: SessionDep,
    state: str = Query(""),
    code: str | None = Query(None),
    error: str | None = Query(None),
) -> RedirectResponse:
    """Google sends the browser here after the user allows (or refuses) access."""
    back = get_settings().frontend_base_url.rstrip("/") + "/videos"
    if error or not code:
        return RedirectResponse(f"{back}?youtube=cancelled", status_code=303)
    try:
        user_id = read_state(state)
        client = yt.get_client()
        tokens = await client.exchange_code(code)
        channel = await client.my_channel(tokens["access_token"])
        await store_secret(
            session, user_id, TOKEN_SECRET, tokens["refresh_token"], kind="oauth",
            description="YouTube channel access (OAuth refresh token)",
        )  # fmt: skip
    except (yt.YouTubeError, VaultUnavailable) as exc:
        log.warning("youtube.connect_failed", error=str(exc))
        return RedirectResponse(f"{back}?youtube=failed", status_code=303)
    conn = await get_connection(session, user_id)
    if conn is None:
        conn = YouTubeConnection(owner_id=user_id, channel_id=channel["id"])
        session.add(conn)
    conn.channel_id = channel["id"]
    conn.channel_title = channel["title"]
    conn.scopes = list(yt.SCOPES)
    conn.last_error = None
    audit(
        session,
        action="youtube.connected",
        user_id=user_id,
        target_type="youtube_channel",
        target_id=channel["id"],
    )
    await session.commit()
    return RedirectResponse(f"{back}?youtube=connected", status_code=303)


@router.post("/youtube/disconnect", status_code=204)
async def youtube_disconnect(request: Request, user: CurrentUser, session: SessionDep) -> Response:
    conn = await get_connection(session, user.id)
    try:
        token = await read_secret(session, user.id, TOKEN_SECRET)
    except Exception:
        token = None
    if token:
        try:
            await yt.get_client().revoke(token)
        except Exception as exc:  # revoking is best effort; the token is deleted either way
            log.info("youtube.revoke_failed", error=exc.__class__.__name__)
    await delete_secret(session, user.id, TOKEN_SECRET)
    if conn is not None:
        await session.delete(conn)
    audit(
        session,
        action="youtube.disconnected",
        user_id=user.id,
        request=request,
        target_type="youtube_channel",
        target_id=conn.channel_id if conn else None,
    )
    await session.commit()
    return Response(status_code=204)
