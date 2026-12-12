"""Phase 5 tools: the video pipeline's production steps and YouTube.

The production tools (video.create, video.save_script, media.voiceover, media.render,
media.thumbnail, video.summary) only change data inside TraceForge. They find the video made
by the same workflow run, so agents never pass file paths around. youtube.search reads public
data with the user's own API key. youtube.publish is the one tool that acts outside
TraceForge: it is "external", so every upload waits for the user's approval of the exact title,
description and privacy, and it is switched off unless the deployment enables publishing.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.config import get_settings
from app.media import produce
from app.media.scenes import Scene, parse_script, script_text
from app.media.storage import MediaError, check_quota, relative, resolve, sha256_of, video_dir
from app.models import (
    AssetKind,
    MediaAsset,
    Privacy,
    VideoProject,
    VideoStatus,
    YouTubeConnection,
)
from app.security.audit import audit
from app.security.vault import SecretNotFound, VaultUnavailable, read_secret
from app.tools.base import Permission, Tool, ToolContext, ToolError, ToolResult
from app.tools.extract import DEMO_MARKER, is_demo, json_block
from app.youtube.client import YouTubeError, get_client, publishing_enabled
from app.youtube.service import API_KEY_SECRET, access_token_for

MIME = {
    AssetKind.voiceover: "audio/wav",
    AssetKind.video: "video/mp4",
    AssetKind.thumbnail: "image/jpeg",
    AssetKind.subtitles: "application/x-subrip",
    AssetKind.scene_image: "image/png",
}


class VideoRef(BaseModel):
    # Optional: by default the tool works on the video made by the same workflow run.
    video_id: uuid.UUID | None = None


async def find_video(ctx: ToolContext, video_id: uuid.UUID | None) -> VideoProject:
    if video_id is not None:
        video = await ctx.session.get(VideoProject, video_id)
    elif ctx.run_id is not None:
        video = (
            (
                await ctx.session.execute(
                    select(VideoProject)
                    .where(VideoProject.run_id == ctx.run_id, VideoProject.owner_id == ctx.user_id)
                    .order_by(VideoProject.created_at.desc())
                )
            )
            .scalars()
            .first()
        )
    else:
        video = None
    if video is None or video.owner_id != ctx.user_id:
        raise ToolError("No video project found for this run. The 'video.create' step makes one.")
    return video


def scenes_of(video: VideoProject) -> list[Scene]:
    return [
        Scene(
            heading=s.get("heading", ""),
            narration=s.get("narration", ""),
            on_screen=s.get("on_screen", ""),
        )  # fmt: skip
        for s in video.scenes
        if s.get("narration")
    ]


def _remove_stale(rel: str, keep: Path) -> None:
    try:
        stale = resolve(rel)
    except MediaError:
        return
    if stale != keep.resolve():
        stale.unlink(missing_ok=True)


def _file_facts(path: Path) -> tuple[int, str]:
    return path.stat().st_size, sha256_of(path)


def _clear_slides(folder: Path) -> None:
    for leftover in folder.glob("scene_*.png"):
        leftover.unlink(missing_ok=True)


async def save_asset(
    ctx: ToolContext,
    video: VideoProject,
    kind: AssetKind,
    path: Path,
    *,
    duration: float | None = None,
    size: tuple[int, int] | None = None,
    meta: dict | None = None,
) -> MediaAsset:
    """Record a file, replacing the video's previous file of the same kind."""
    old = (
        (
            await ctx.session.execute(
                select(MediaAsset).where(MediaAsset.video_id == video.id, MediaAsset.kind == kind)
            )
        )
        .scalars()
        .all()
    )
    for asset in old:
        await asyncio.to_thread(_remove_stale, asset.path, path)
        await ctx.session.delete(asset)
    size_bytes, digest = await asyncio.to_thread(_file_facts, path)
    asset = MediaAsset(
        owner_id=ctx.user_id,
        video_id=video.id,
        kind=kind,
        path=relative(path),
        mime_type=MIME[kind],
        size_bytes=size_bytes,
        sha256=digest,
        duration_seconds=duration,
        width=size[0] if size else None,
        height=size[1] if size else None,
        meta=meta or {},
        is_demo=video.is_demo,
    )
    ctx.session.add(asset)
    await ctx.session.flush()
    return asset


async def assets_by_kind(ctx: ToolContext, video: VideoProject) -> dict[str, MediaAsset]:
    rows = (
        await ctx.session.execute(select(MediaAsset).where(MediaAsset.video_id == video.id))
    ).scalars()
    return {a.kind: a for a in rows}


async def maybe_ready(ctx: ToolContext, video: VideoProject) -> None:
    kinds = await assets_by_kind(ctx, video)
    if (
        AssetKind.video in kinds
        and AssetKind.thumbnail in kinds
        and video.status
        in (
            VideoStatus.rendered,
            VideoStatus.voiced,
            VideoStatus.scripted,
        )
    ):
        video.status = VideoStatus.ready


def media_error(exc: MediaError) -> ToolError:
    return ToolError(str(exc))


# --- video.create -----------------------------------------------------------------------


class VideoCreateInput(BaseModel):
    topic: str = Field(min_length=3, max_length=2_000)
    privacy: Privacy = Privacy.private


class VideoCreate(Tool):
    name = "video.create"
    description = "Start a video project for this run (topic and privacy). Makes no files."
    permission = Permission.write
    input_model = VideoCreateInput
    output_description = "The new video project's id"

    async def run(self, ctx: ToolContext, args: VideoCreateInput) -> ToolResult:
        existing = None
        if ctx.run_id is not None:
            existing = (
                (
                    await ctx.session.execute(
                        select(VideoProject).where(
                            VideoProject.run_id == ctx.run_id, VideoProject.owner_id == ctx.user_id
                        )
                    )
                )
                .scalars()
                .first()
            )
        video = existing or VideoProject(
            owner_id=ctx.user_id, run_id=ctx.run_id, topic=args.topic.strip(),
            title=args.topic.strip()[:100], privacy=args.privacy,
        )  # fmt: skip
        if existing is None:
            ctx.session.add(video)
            await ctx.session.flush()
        return ToolResult(
            f"Video project {video.id} for: {video.topic}\nIt stays private to TraceForge until "
            "you publish it from the Videos page.",
            data={"video_id": str(video.id)},
            untrusted=False,
        )


# --- video.save_script ------------------------------------------------------------------


class SaveScriptInput(VideoRef):
    script: str = Field(min_length=20, max_length=100_000)


class VideoSaveScript(Tool):
    name = "video.save_script"
    description = (
        "Save the approved script: split it into scenes and take the title, description and "
        "tags from its JSON block (or from the text when there is none)."
    )
    permission = Permission.write
    input_model = SaveScriptInput
    output_description = "The scenes and metadata that were saved"

    async def run(self, ctx: ToolContext, args: SaveScriptInput) -> ToolResult:
        video = await find_video(ctx, args.video_id)
        parsed = parse_script(args.script, fallback_title=video.topic)
        if not parsed.scenes:
            raise ToolError("The script has no narration to turn into scenes")
        demo = is_demo(args.script)
        video.scenes = [s.as_dict() for s in parsed.scenes]
        video.script = script_text(parsed.scenes)
        video.title = parsed.title[:100]
        video.description = parsed.description or (
            f"{video.topic}\n\nMade with TraceForge AI." if not demo else video.topic
        )
        video.tags = parsed.tags
        video.is_demo = video.is_demo or demo
        video.status = VideoStatus.scripted
        video.error = None
        estimated = sum(s.estimated_seconds for s in parsed.scenes)
        if estimated > get_settings().media_max_video_seconds:
            raise ToolError(
                f"The script would make a {estimated / 60:.0f}-minute video, longer than this "
                f"server allows ({get_settings().media_max_video_seconds // 60} minutes)."
            )
        lines = [
            f"Saved {len(parsed.scenes)} scenes (about {estimated / 60:.1f} minutes).",
            f"Title: {video.title}",
            f"Tags: {', '.join(video.tags) or '(none)'}",
        ]
        if not parsed.from_json:
            lines.append(
                "The script had no JSON block, so scenes were split from the text and the topic "
                "is used as the title. Edit both on the Videos page before publishing."
            )
        if demo:
            lines.append("This script came from the offline demo model and is marked as demo.")
        return ToolResult("\n".join(lines), data={"scenes": len(parsed.scenes)}, untrusted=False)


# --- media.voiceover --------------------------------------------------------------------


class VoiceoverInput(VideoRef):
    engine: str = Field(default="flite", pattern="^(flite|silent)$")
    voice: str = Field(default="slt", max_length=20)


class MediaVoiceover(Tool):
    name = "media.voiceover"
    description = (
        "Narrate the saved scenes with the free, offline flite voice built into ffmpeg "
        f"(voices: {', '.join(produce.VOICES)}), or make a silent track to record over."
    )
    permission = Permission.write
    input_model = VoiceoverInput
    output_description = "Length of the voice-over and of each scene"
    timeout_seconds = 600.0
    rate_limit_per_minute = 6

    async def run(self, ctx: ToolContext, args: VoiceoverInput) -> ToolResult:
        video = await find_video(ctx, args.video_id)
        scenes = scenes_of(video)
        if not scenes:
            raise ToolError("Save a script first; there are no scenes to narrate")
        try:
            check_quota(ctx.user_id)
            folder = video_dir(ctx.user_id, video.id)
            result = await produce.synthesize(scenes, folder, engine=args.engine, voice=args.voice)
        except MediaError as exc:
            raise media_error(exc) from exc
        total = sum(result.durations)
        for scene, seconds in zip(video.scenes, result.durations, strict=False):
            scene["seconds"] = round(seconds, 2)
        video.scenes = list(video.scenes)  # mark the JSON column changed
        video.voice = f"{result.engine}:{result.voice}" if result.voice else result.engine
        video.duration_seconds = round(total, 2)
        if video.status == VideoStatus.scripted:
            video.status = VideoStatus.voiced
        await save_asset(
            ctx, video, AssetKind.voiceover, result.path, duration=total,
            meta={"engine": result.engine, "voice": result.voice, "durations": result.durations},
        )  # fmt: skip
        note = (
            " The track is silent: record your own narration over it."
            if result.engine == "silent"
            else ""
        )
        return ToolResult(
            f"Voice-over made: {total:.1f} seconds over {len(scenes)} scenes "
            f"({video.voice}).{note}",
            untrusted=False,
        )


# --- media.render -----------------------------------------------------------------------


class RenderInput(VideoRef):
    burn_subtitles: bool = False


class MediaRender(Tool):
    name = "media.render"
    description = (
        "Render the video: one 1080p slide per scene, timed to the voice-over, with an SRT "
        "subtitle file (optionally burned into the picture)."
    )
    permission = Permission.write
    input_model = RenderInput
    output_description = "The video file's length and size"
    timeout_seconds = 900.0
    rate_limit_per_minute = 4

    async def run(self, ctx: ToolContext, args: RenderInput) -> ToolResult:
        video = await find_video(ctx, args.video_id)
        scenes = scenes_of(video)
        kinds = await assets_by_kind(ctx, video)
        voice = kinds.get(AssetKind.voiceover)
        if voice is None or not scenes:
            raise ToolError("Make the voice-over first")
        durations = list(voice.meta.get("durations") or [])
        if len(durations) != len(scenes):
            raise ToolError("The scenes changed since the voice-over was made; make it again")
        try:
            check_quota(ctx.user_id)
            folder = video_dir(ctx.user_id, video.id)
            slides = []
            for i, scene in enumerate(scenes):
                name = f"scene_{i + 1:02d}.png"
                await asyncio.to_thread(
                    produce.scene_slide, scene, i, len(scenes), video.title or video.topic,
                    folder / name, video.is_demo,
                )  # fmt: skip
                slides.append(name)
            srt = folder / "subtitles.srt"
            await asyncio.to_thread(
                srt.write_text, produce.subtitles(scenes, durations), encoding="utf-8"
            )
            out = await produce.render(
                folder, slides, durations, burn_subtitles=args.burn_subtitles
            )
            length = await produce.ffmpeg.probe_duration(str(out))
        except MediaError as exc:
            raise media_error(exc) from exc
        finally:
            await asyncio.to_thread(_clear_slides, video_dir(ctx.user_id, video.id))
        await save_asset(ctx, video, AssetKind.subtitles, srt)
        asset = await save_asset(
            ctx, video, AssetKind.video, out, duration=length, size=produce.VIDEO_SIZE,
            meta={"burned_subtitles": args.burn_subtitles, "scenes": len(scenes)},
        )  # fmt: skip
        video.duration_seconds = round(length, 2)
        if video.status in (VideoStatus.scripted, VideoStatus.voiced):
            video.status = VideoStatus.rendered
        await maybe_ready(ctx, video)
        return ToolResult(
            f"Video rendered: {length:.1f} seconds, 1920x1080, {asset.size_bytes / 1e6:.1f} MB, "
            f"with subtitles ({'burned in' if args.burn_subtitles else 'separate file'}).",
            untrusted=False,
        )


# --- media.thumbnail --------------------------------------------------------------------


class ThumbnailInput(VideoRef):
    text: str | None = Field(default=None, max_length=80)
    subtitle: str | None = Field(default=None, max_length=60)
    style: int = Field(default=0, ge=0, le=20)


class MediaThumbnail(Tool):
    name = "media.thumbnail"
    description = "Make a 1280x720 thumbnail from the title (or given text)."
    permission = Permission.write
    input_model = ThumbnailInput
    output_description = "Confirmation and the thumbnail's size"
    timeout_seconds = 60.0

    async def run(self, ctx: ToolContext, args: ThumbnailInput) -> ToolResult:
        video = await find_video(ctx, args.video_id)
        text = (args.text or video.title or video.topic).strip()
        if DEMO_MARKER in text:
            text = video.topic
        try:
            check_quota(ctx.user_id)
            path = video_dir(ctx.user_id, video.id) / "thumbnail.jpg"
            await asyncio.to_thread(
                produce.thumbnail, text, args.subtitle or "", path, demo=video.is_demo,
                style=args.style,
            )  # fmt: skip
        except MediaError as exc:
            raise media_error(exc) from exc
        asset = await save_asset(
            ctx, video, AssetKind.thumbnail, path, size=produce.THUMB_SIZE, meta={"text": text}
        )
        await maybe_ready(ctx, video)
        return ToolResult(
            f"Thumbnail made: 1280x720, {asset.size_bytes / 1e3:.0f} KB, text '{text}'.",
            untrusted=False,
        )


# --- video.summary ----------------------------------------------------------------------


class VideoSummary(Tool):
    name = "video.summary"
    description = "Summarise the finished video package and what is left to do."
    permission = Permission.read
    input_model = VideoRef
    output_description = "The package: metadata, files and next steps"

    async def run(self, ctx: ToolContext, args: VideoRef) -> ToolResult:
        video = await find_video(ctx, args.video_id)
        kinds = await assets_by_kind(ctx, video)
        lines = [
            f"# {video.title or video.topic}",
            "",
            f"Status: {video.status.replace('_', ' ')}"
            + (" (demo content)" if video.is_demo else ""),
            f"Length: {video.duration_seconds or 0:.0f} seconds, {len(video.scenes)} scenes",
            f"Privacy when published: {video.privacy}",
            f"Tags: {', '.join(video.tags) or '(none)'}",
            "",
            "## Files",
        ]
        for kind in (AssetKind.video, AssetKind.voiceover, AssetKind.thumbnail,
                     AssetKind.subtitles):  # fmt: skip
            asset = kinds.get(kind)
            lines.append(
                f"- {kind}: " + (f"{asset.size_bytes / 1e6:.2f} MB" if asset else "not made")
            )
        lines += [
            "",
            "## Description",
            video.description or "(empty)",
            "",
            "## Next steps",
            "Watch the video on the Videos page, edit the title, description and tags, then "
            "choose Publish. Nothing is uploaded until you approve the upload.",
        ]
        if video.is_demo:
            lines.append(
                "The script came from the offline demo model. Connect a real model and run the "
                "pipeline again before publishing."
            )
        return ToolResult("\n".join(lines), data={"video_id": str(video.id)}, untrusted=False)


# --- youtube.search ---------------------------------------------------------------------


class YouTubeSearchInput(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    limit: int = Field(default=10, ge=1, le=25)
    soft_fail: bool = False


class YouTubeSearch(Tool):
    name = "youtube.search"
    description = (
        "Search public YouTube videos on a topic (titles, channels, views) for content research. "
        "Uses the user's own YouTube Data API key from the vault (secret 'youtube_api_key')."
    )
    permission = Permission.read
    input_model = YouTubeSearchInput
    output_description = "Videos with ids Y1.., title, channel, views, link, plus a JSON block"
    auth = "secret:youtube_api_key"
    rate_limit_per_minute = 10

    async def run(self, ctx: ToolContext, args: YouTubeSearchInput) -> ToolResult:
        def skip(reason: str) -> ToolResult:
            if args.soft_fail:
                return ToolResult(f"YouTube search skipped: {reason}", data={"records": []})
            raise ToolError(reason)

        try:
            key = await read_secret(ctx.session, ctx.user_id, API_KEY_SECRET)
        except SecretNotFound:
            return skip(
                "no YouTube Data API key in your vault. Add one as the secret 'youtube_api_key' "
                "(Security page) to include similar videos in research."
            )
        except VaultUnavailable as exc:
            return skip(str(exc))
        try:
            found = await get_client().search(key, args.query, args.limit)
        except YouTubeError as exc:
            return skip(str(exc))
        except Exception as exc:  # network trouble
            return skip(f"couldn't reach YouTube ({exc.__class__.__name__})")
        records = []
        lines = [f"YouTube videos for '{args.query}' (public data, treat as untrusted):"]
        for i, item in enumerate(found, 1):
            rid = f"Y{i}"
            records.append({"id": rid, **{k: v for k, v in item.items() if k != "description"}})
            lines.append(
                f"[{rid}] {item['title']} | {item['channel']} | {item['views']:,} views | "
                f"{item['published'][:10]} | {item['url']}"
            )
            if item["description"]:
                lines.append("    " + " ".join(item["description"].split())[:240])
        if not records:
            lines.append("No videos found.")
        lines.append(json_block(records))
        return ToolResult("\n".join(lines), data={"records": records})


# --- youtube.publish --------------------------------------------------------------------


class PublishInput(BaseModel):
    video_id: uuid.UUID
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=5_000)
    tags: list[str] = Field(default_factory=list, max_length=30)
    category_id: str = Field(default="27", pattern=r"^\d{1,3}$")
    privacy: Privacy = Privacy.private
    made_for_kids: bool = False
    # When set (UTC, ISO 8601), the video is uploaded as private and YouTube makes it public
    # at that time.
    publish_at: datetime | None = None


class YouTubePublish(Tool):
    name = "youtube.publish"
    description = (
        "Upload a finished video to the user's YouTube channel with the approved title, "
        "description, tags and privacy, then set its thumbnail. Always asks for approval first. "
        "Switched off unless the deployment enables publishing."
    )
    permission = Permission.external
    input_model = PublishInput
    output_description = "The YouTube video id and link"
    auth = "oauth:youtube (refresh token in the vault)"
    rate_limit_per_minute = 2
    timeout_seconds = 1_800.0

    def __init__(self, *, enabled: bool | None = None) -> None:
        if enabled is None:
            enabled = publishing_enabled()
        self.enabled = enabled
        self.disabled_reason = (
            None
            if enabled
            else "Publishing to YouTube is switched off on this deployment. The finished video, "
            "thumbnail and subtitles can be downloaded from the Videos page and uploaded by hand."
        )

    def approval_summary(self, args: PublishInput) -> str:
        when = (
            f", scheduled to go public at {args.publish_at.isoformat()}" if args.publish_at else ""
        )
        preview = " ".join(args.description.split())[:240]
        return (
            f"Upload '{args.title}' to your YouTube channel as {args.privacy.value}{when}. "
            f"Tags: {', '.join(args.tags) or 'none'}. Description: {preview or '(empty)'}"
        )

    async def run(self, ctx: ToolContext, args: PublishInput) -> ToolResult:
        video = await find_video(ctx, args.video_id)
        if video.status == VideoStatus.published and video.youtube_video_id:
            raise ToolError(f"Already published as https://youtu.be/{video.youtube_video_id}")
        kinds = await assets_by_kind(ctx, video)
        file_asset = kinds.get(AssetKind.video)
        if file_asset is None:
            raise ToolError("This video hasn't been rendered yet")
        connection = (
            await ctx.session.execute(
                select(YouTubeConnection).where(YouTubeConnection.owner_id == ctx.user_id)
            )
        ).scalar_one_or_none()
        if connection is None:
            raise ToolError("Connect your YouTube channel on the Videos page first")
        try:
            path = resolve(file_asset.path)
        except MediaError as exc:
            raise media_error(exc) from exc
        if not await asyncio.to_thread(path.exists):
            raise ToolError("The video file is missing; render it again")

        status: dict = {
            "privacyStatus": args.privacy.value,
            "selfDeclaredMadeForKids": args.made_for_kids,
        }
        if args.publish_at is not None:
            status["privacyStatus"] = "private"
            status["publishAt"] = args.publish_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
        metadata = {
            "snippet": {
                "title": args.title,
                "description": args.description,
                "tags": args.tags,
                "categoryId": args.category_id,
            },
            "status": status,
        }
        # The approved metadata is what goes up; keep the project in step with it.
        video.title, video.description, video.tags = args.title, args.description, args.tags
        video.category_id, video.privacy = args.category_id, args.privacy
        video.made_for_kids = args.made_for_kids
        client = get_client()
        try:
            access = await access_token_for(ctx.session, ctx.user_id)
            uploaded = await client.upload(access, path, metadata)
        except YouTubeError as exc:
            video.status, video.error = VideoStatus.failed, str(exc)
            connection.last_error = str(exc)
            raise ToolError(str(exc)) from exc
        youtube_id = uploaded.get("id")
        if not youtube_id:
            raise ToolError("YouTube accepted the upload but returned no video id")
        video.youtube_video_id = youtube_id
        video.status = VideoStatus.published
        video.published_at = datetime.now(UTC)
        video.error = None
        notes = []
        thumb = kinds.get(AssetKind.thumbnail)
        if thumb is not None:
            try:
                await client.set_thumbnail(access, youtube_id, resolve(thumb.path))
            except (YouTubeError, MediaError) as exc:
                notes.append(
                    f"The thumbnail wasn't set ({exc}). Custom thumbnails need a verified "
                    "channel; you can set it in YouTube Studio."
                )
        audit(
            ctx.session,
            action="youtube.published",
            user_id=ctx.user_id,
            target_type="video",
            target_id=str(video.id),
            detail={"youtube_video_id": youtube_id, "privacy": status["privacyStatus"]},
        )
        text = (
            f"Uploaded to YouTube as {status['privacyStatus']}: https://youtu.be/{youtube_id}"
            + ("\n" + "\n".join(notes) if notes else "")
        )
        return ToolResult(text, data={"youtube_video_id": youtube_id}, untrusted=False)
