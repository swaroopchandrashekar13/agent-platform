"""A small YouTube API client over httpx.

It only talks to Google's fixed API hosts, so it doesn't go through the user-URL SSRF guard;
the one URL that comes back from Google (the resumable-upload session) is checked to be on
googleapis.com before anything is sent to it. Tests pass a mock transport.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import httpx

from app.core.config import get_settings
from app.tools.http import USER_AGENT

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - public Google endpoint
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD_API = "https://www.googleapis.com/upload/youtube/v3"
ANALYTICS_API = "https://youtubeanalytics.googleapis.com/v2/reports"
SCOPES = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
)
CHUNK = 8 * 1024 * 1024


class YouTubeError(Exception):
    """A YouTube or Google API call failed. The message is safe to show the user."""


def oauth_configured() -> bool:
    s = get_settings()
    return bool(s.youtube_client_id and s.youtube_client_secret)


def publishing_enabled() -> bool:
    return bool(get_settings().youtube_publish_enabled and oauth_configured())


def authorization_url(state: str) -> str:
    s = get_settings()
    if not oauth_configured():
        raise YouTubeError("YouTube isn't set up on this deployment (no OAuth client)")
    query = {
        "client_id": s.youtube_client_id,
        "redirect_uri": s.youtube_redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{AUTH_URL}?{urlencode(query)}"


def _error(resp: httpx.Response, what: str) -> YouTubeError:
    reason = ""
    try:
        body = resp.json()
        err = body.get("error")
        if isinstance(err, dict):
            reason = err.get("message") or ""
            errors = err.get("errors") or []
            if errors and isinstance(errors[0], dict) and errors[0].get("reason"):
                reason = f"{errors[0]['reason']}: {reason}"
        elif isinstance(err, str):
            reason = body.get("error_description") or err
    except (ValueError, AttributeError):
        reason = resp.text[:200]
    return YouTubeError(f"{what} failed ({resp.status_code}){': ' + reason if reason else ''}")


class YouTubeClient:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.transport = transport

    def _http(self, timeout: float = 30.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self.transport,
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=False,
        )

    async def exchange_code(self, code: str) -> dict:
        s = get_settings()
        if s.youtube_client_secret is None:
            raise RuntimeError("s.youtube_client_secret is missing")
        async with self._http() as http:
            resp = await http.post(
                TOKEN_URL,
                data={
                    "code": code,
                    "client_id": s.youtube_client_id,
                    "client_secret": s.youtube_client_secret.get_secret_value(),
                    "redirect_uri": s.youtube_redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
        if resp.status_code != 200:
            raise _error(resp, "Connecting to Google")
        tokens = resp.json()
        if not tokens.get("refresh_token"):
            raise YouTubeError(
                "Google didn't return a refresh token. Remove TraceForge from your Google "
                "account's third-party access and connect again."
            )
        return tokens

    async def access_token(self, refresh_token: str) -> str:
        s = get_settings()
        if not oauth_configured():
            raise YouTubeError("YouTube isn't set up on this deployment (no OAuth client)")
        if s.youtube_client_secret is None:
            raise RuntimeError("s.youtube_client_secret is missing")
        async with self._http() as http:
            resp = await http.post(
                TOKEN_URL,
                data={
                    "refresh_token": refresh_token,
                    "client_id": s.youtube_client_id,
                    "client_secret": s.youtube_client_secret.get_secret_value(),
                    "grant_type": "refresh_token",
                },
            )
        if resp.status_code != 200:
            raise _error(resp, "Refreshing your YouTube sign-in")
        return resp.json()["access_token"]

    async def revoke(self, token: str) -> None:
        async with self._http() as http:
            await http.post(REVOKE_URL, data={"token": token})

    async def my_channel(self, access: str) -> dict:
        async with self._http() as http:
            resp = await http.get(
                f"{API}/channels",
                params={"part": "snippet", "mine": "true"},
                headers={"Authorization": f"Bearer {access}"},
            )
        if resp.status_code != 200:
            raise _error(resp, "Reading your channel")
        items = resp.json().get("items") or []
        if not items:
            raise YouTubeError("This Google account has no YouTube channel yet")
        return {"id": items[0]["id"], "title": items[0].get("snippet", {}).get("title", "")}

    async def upload(self, access: str, video: Path, metadata: dict) -> dict:
        """Resumable upload: open a session with the metadata, then send the file."""
        size = (await asyncio.to_thread(video.stat)).st_size
        async with self._http(timeout=600.0) as http:
            start = await http.post(
                f"{UPLOAD_API}/videos",
                params={"uploadType": "resumable", "part": "snippet,status"},
                headers={
                    "Authorization": f"Bearer {access}",
                    "Content-Type": "application/json; charset=UTF-8",
                    "X-Upload-Content-Length": str(size),
                    "X-Upload-Content-Type": "video/mp4",
                },
                content=json.dumps(metadata),
            )
            if start.status_code != 200:
                raise _error(start, "Starting the upload")
            location = start.headers.get("Location", "")
            host = urlsplit(location).hostname or ""
            if urlsplit(location).scheme != "https" or not (
                host == "googleapis.com" or host.endswith(".googleapis.com")
            ):
                raise YouTubeError("YouTube returned an unexpected upload address; stopped")

            async def chunks() -> AsyncIterator[bytes]:
                with video.open("rb") as fh:
                    while block := fh.read(CHUNK):
                        yield block

            done = await http.put(
                location,
                headers={
                    "Authorization": f"Bearer {access}",
                    "Content-Type": "video/mp4",
                    "Content-Length": str(size),
                },
                content=chunks(),
            )
        if done.status_code not in (200, 201):
            raise _error(done, "Uploading the video")
        return done.json()

    async def set_thumbnail(self, access: str, video_id: str, image: Path) -> None:
        async with self._http(timeout=120.0) as http:
            resp = await http.post(
                f"{UPLOAD_API}/thumbnails/set",
                params={"videoId": video_id},
                headers={"Authorization": f"Bearer {access}", "Content-Type": "image/jpeg"},
                content=await asyncio.to_thread(image.read_bytes),
            )
        if resp.status_code != 200:
            raise _error(resp, "Setting the thumbnail")

    async def statistics(self, access: str, video_ids: list[str]) -> dict[str, dict]:
        async with self._http() as http:
            resp = await http.get(
                f"{API}/videos",
                params={"part": "statistics", "id": ",".join(video_ids[:50])},
                headers={"Authorization": f"Bearer {access}"},
            )
        if resp.status_code != 200:
            raise _error(resp, "Reading video statistics")
        return {item["id"]: item.get("statistics", {}) for item in resp.json().get("items", [])}

    async def analytics(self, access: str, video_id: str, start: date, end: date) -> dict | None:
        async with self._http() as http:
            resp = await http.get(
                ANALYTICS_API,
                params={
                    "ids": "channel==MINE",
                    "startDate": start.isoformat(),
                    "endDate": end.isoformat(),
                    "metrics": "views,estimatedMinutesWatched,averageViewDuration,"
                    "subscribersGained",
                    "filters": f"video=={video_id}",
                },
                headers={"Authorization": f"Bearer {access}"},
            )
        if resp.status_code != 200:
            raise _error(resp, "Reading YouTube Analytics")
        body = resp.json()
        rows = body.get("rows") or []
        if not rows:
            return None
        names = [h["name"] for h in body.get("columnHeaders", [])]
        return dict(zip(names, rows[0], strict=False))

    async def search(self, api_key: str, query: str, limit: int) -> list[dict]:
        """Public video search with the user's own Data API key (free quota)."""
        async with self._http() as http:
            found = await http.get(
                f"{API}/search",
                params={
                    "part": "snippet",
                    "type": "video",
                    "q": query,
                    "maxResults": limit,
                    "order": "relevance",
                    "key": api_key,
                },
            )
            if found.status_code != 200:
                raise _error(found, "Searching YouTube")
            items = found.json().get("items") or []
            ids = [i["id"]["videoId"] for i in items if i.get("id", {}).get("videoId")]
            stats: dict[str, dict] = {}
            if ids:
                detail = await http.get(
                    f"{API}/videos",
                    params={
                        "part": "statistics,contentDetails",
                        "id": ",".join(ids),
                        "key": api_key,
                    },
                )
                if detail.status_code == 200:
                    stats = {v["id"]: v for v in detail.json().get("items", [])}
        out = []
        for item in items:
            vid = item.get("id", {}).get("videoId")
            if not vid:
                continue
            snippet = item.get("snippet", {})
            info = stats.get(vid, {})
            out.append(
                {
                    "video_id": vid,
                    "title": snippet.get("title", ""),
                    "channel": snippet.get("channelTitle", ""),
                    "published": snippet.get("publishedAt", ""),
                    "description": snippet.get("description", ""),
                    "views": int(info.get("statistics", {}).get("viewCount", 0) or 0),
                    "duration": info.get("contentDetails", {}).get("duration", ""),
                    "url": f"https://www.youtube.com/watch?v={vid}",
                }
            )
        return out


_client: YouTubeClient | None = None


def get_client() -> YouTubeClient:
    global _client
    if _client is None:
        _client = YouTubeClient()
    return _client


def set_client(client: YouTubeClient | None) -> None:
    """Tests swap in a client with a mock transport."""
    global _client
    _client = client
