"""Checks and trims the dashboard the studio sends, and reads pasted YouTube links.

The studio is the owner's own program, but its dashboard carries text from elsewhere: video
titles found on YouTube, error messages, descriptions. So nothing is stored as sent. Only the
fields the Channels page shows are kept, every one is checked for type and length, and links
are never taken from the studio: the page builds them itself from checked YouTube video ids.
Local file paths (the studio's "files" list) are dropped, because they mean nothing here.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, urlparse

MAX_CHANNELS = 20
MAX_VIDEOS = 3000
MAX_STAGES = 20

STATES = ("in_production", "upload", "review", "failed", "out", "idle", "queued")
COUNT_KEYS = (*STATES, "on_youtube", "public")
PRIVACY = ("public", "unlisted", "private")
# The keys the studio gives its videos: queue items, hand-made stories, Fatal Flaws runs and
# videos found on a channel's YouTube page.
KEY = re.compile(
    r"^(q\d{1,12}|p[A-Za-z0-9_.-]{1,100}|ff-[A-Za-z0-9_-]{1,100}|yt-[A-Za-z0-9_-]{6,20})$"
)
# The keys the studio accepts a "Mark as uploaded" for (studio/manual.py).
TICKABLE = re.compile(r"^(q\d{1,12}|p[A-Za-z0-9_.-]{1,100}|ff-[A-Za-z0-9_-]{1,100})$")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
STAGE_KEY = re.compile(r"^[a-z_]{1,30}$")
LINK_ID = re.compile(r"^[A-Za-z0-9_-]{6,20}$")
VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
HOSTS = (
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "studio.youtube.com",
    "youtu.be",
    "www.youtube-nocookie.com",
)


class BadSnapshot(ValueError):
    pass


class BadLink(ValueError):
    pass


def _text(value: Any, limit: int) -> str:
    if value is None or isinstance(value, dict | list):
        return ""
    return CONTROL.sub("", str(value)).strip()[:limit]


def _opt_text(value: Any, limit: int) -> str | None:
    return _text(value, limit) or None


def _when(value: Any) -> str | None:
    text = _text(value, 40)
    if not text:
        return None
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return text


def _int(value: Any, top: int = 1_000_000) -> int:
    if isinstance(value, bool):
        return int(value)
    try:
        n = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, min(n, top))


def _stage_index(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return -1
    return value if 0 <= value <= 50 else -1


def _bool(value: Any) -> bool:
    return value is True


def _counts(value: Any) -> dict[str, int]:
    value = value if isinstance(value, dict) else {}
    return {k: _int(value.get(k)) for k in COUNT_KEYS}


def _link(value: Any) -> dict | None:
    if not isinstance(value, dict):
        return None
    video_id = _text(value.get("id"), 20)
    if not LINK_ID.match(video_id):
        return None
    privacy = _text(value.get("privacy"), 10).lower()
    kind = "Short" if _text(value.get("kind"), 10).lower() == "short" else "Video"
    return {"kind": kind, "id": video_id, "privacy": privacy if privacy in PRIVACY else "private"}


def _links(value: Any) -> list[dict]:
    out, seen = [], set()
    for item in value if isinstance(value, list) else []:
        link = _link(item)
        if link and link["id"] not in seen:
            seen.add(link["id"])
            out.append(link)
        if len(out) >= 10:
            break
    return out


def watch_links(link: dict) -> dict:
    """Where to watch an upload and where to manage it, built here from its checked id."""
    path = f"shorts/{link['id']}" if link["kind"] == "Short" else f"watch?v={link['id']}"
    return {
        **link,
        "watch": f"https://www.youtube.com/{path}",
        "studio": f"https://studio.youtube.com/video/{link['id']}/edit",
    }


def _stage_list(value: Any, with_count: bool) -> list[dict]:
    out = []
    for item in (value if isinstance(value, list) else [])[:MAX_STAGES]:
        if not isinstance(item, dict):
            continue
        key = _text(item.get("key"), 30)
        if not STAGE_KEY.match(key):
            continue
        entry = {"key": key, "name": _text(item.get("name"), 60) or key}
        if with_count:
            entry["count"] = _int(item.get("count"))
        out.append(entry)
    return out


def _channel(value: Any) -> dict | None:
    if not isinstance(value, dict):
        return None
    slug = _text(value.get("slug"), 63)
    if not SLUG.match(slug):
        return None
    colour = value.get("colour")
    colours = (
        [c for c in colour if isinstance(c, str) and COLOUR.match(c)]
        if isinstance(colour, list)
        else []
    )
    synced = value.get("synced") if isinstance(value.get("synced"), dict) else None
    try:
        per_week = max(0.0, min(float(value.get("per_week") or 0), 100.0))
    except (TypeError, ValueError):
        per_week = 0.0
    return {
        "slug": slug,
        "name": _text(value.get("name"), 80) or slug,
        "handle": _text(value.get("handle"), 80),
        "made_in": _text(value.get("made_in"), 40),
        "external": _bool(value.get("external")),
        "colour": colours[:2] if len(colours) >= 2 else ["#6b7b80", "#9aabb0"],
        "per_week": per_week,
        "paused": _bool(value.get("paused")),
        "reason": _opt_text(value.get("reason"), 200),
        "next_due": _when(value.get("next_due")),
        "offline": _bool(value.get("offline")),
        "counts": _counts(value.get("counts")),
        "stages": _stage_list(value.get("stages"), with_count=True),
        "synced": None
        if synced is None
        else {
            "source": "api" if synced.get("source") == "api" else "feed",
            "fetched_at": _when(synced.get("fetched_at")),
            "error": _opt_text(synced.get("error"), 300),
        },
    }


def _meta(value: Any) -> dict | None:
    if not isinstance(value, dict):
        return None
    return {
        "title": _text(value.get("title"), 200),
        "description": _text(value.get("description"), 5000),
        "tags": _text(value.get("tags"), 600),
    }


def _video(value: Any, slugs: set[str]) -> dict | None:
    if not isinstance(value, dict):
        return None
    key = _text(value.get("key"), 120)
    channel = _text(value.get("channel"), 63)
    state = _text(value.get("state"), 20)
    if not KEY.match(key) or channel not in slugs or state not in STATES:
        return None
    stage = _text(value.get("stage"), 30)
    return {
        "key": key,
        "channel": channel,
        "title": _text(value.get("title"), 300) or "Untitled",
        "state": state,
        "state_name": _text(value.get("state_name"), 40),
        "where": _text(value.get("where"), 200),
        "stage": stage if STAGE_KEY.match(stage) else None,
        "stage_name": _text(value.get("stage_name"), 60),
        "stage_index": _stage_index(value.get("stage_index")),
        "made_in": _opt_text(value.get("made_in"), 40),
        "external": _bool(value.get("external")),
        "ticked": _bool(value.get("ticked")),
        "found_on_youtube": _bool(value.get("found_on_youtube")),
        "uploaded_at": _when(value.get("uploaded_at")),
        "started_at": _when(value.get("started_at")),
        "note": _opt_text(value.get("note"), 300),
        "error": _opt_text(value.get("error"), 500),
        "attempts": _int(value.get("attempts"), 1000),
        "links": _links(value.get("links")),
        "suggest": _links(value.get("suggest"))[:3],
        "meta": _meta(value.get("meta")) if state == "upload" else None,
    }


def clean(raw: Any) -> dict:
    """The studio's dashboard as the portal keeps it. BadSnapshot when it isn't one."""
    if not isinstance(raw, dict) or not isinstance(raw.get("channels"), list):
        raise BadSnapshot("That isn't the studio's dashboard.")
    if not isinstance(raw.get("videos"), list):
        raise BadSnapshot("The studio's dashboard has no list of videos.")
    if len(raw["channels"]) > MAX_CHANNELS or len(raw["videos"]) > MAX_VIDEOS:
        raise BadSnapshot("The studio's dashboard is larger than the portal keeps.")
    channels = [c for c in map(_channel, raw["channels"]) if c]
    slugs = {c["slug"] for c in channels}
    videos = [v for v in (_video(v, slugs) for v in raw["videos"]) if v]
    return {
        "on": _bool(raw.get("on")),
        "creator_os": "offline" if raw.get("creator_os") == "offline" else "online",
        "looking": _bool(raw.get("looking")),
        "by_hand": raw.get("by_hand") is not False,
        "stages": _stage_list(raw.get("stages"), with_count=False),
        "states": [
            {"key": s["key"], "name": _text(s.get("name"), 40)}
            for s in (raw.get("states") if isinstance(raw.get("states"), list) else [])
            if isinstance(s, dict) and s.get("key") in STATES
        ],
        "total": _counts(raw.get("total")),
        "channels": channels,
        "videos": videos,
        "problem": _opt_text(raw.get("problem"), 300),
    }


def for_page(snapshot: dict) -> dict:
    """The stored dashboard with watch and YouTube Studio links added to every upload."""
    videos = [
        {
            **v,
            "links": [watch_links(x) for x in v["links"]],
            "suggest": [watch_links(x) for x in v["suggest"]],
        }
        for v in snapshot.get("videos", [])
    ]
    return {**snapshot, "videos": videos}


def video_id(text: str | None) -> str | None:
    """The video id in a pasted YouTube link (watch, Shorts, youtu.be, live, embed or YouTube
    Studio), or a bare id. None for an empty box; BadLink for anything else. Same rules as the
    studio's own studio/manual.py, so a link the portal takes is one the studio takes too."""
    text = (text or "").strip()
    if not text:
        return None
    if VIDEO_ID.match(text):
        return text
    url = urlparse(text if "://" in text else "https://" + text)
    host = (url.hostname or "").lower()
    if host not in HOSTS:
        raise BadLink(
            "That isn't a YouTube link. Paste the link from YouTube or YouTube Studio, or just the video's id."
        )
    parts = [p for p in url.path.split("/") if p]
    found = None
    if host == "youtu.be" and parts:
        found = parts[0]
    elif parse_qs(url.query).get("v"):
        found = parse_qs(url.query)["v"][0]
    elif len(parts) >= 2 and parts[0] in ("shorts", "live", "embed", "v", "video"):
        found = parts[1]
    if not found or not VIDEO_ID.match(found):
        raise BadLink(
            "That link doesn't name a video. Paste the video's own link, for example youtube.com/watch?v=…"
        )
    return found
