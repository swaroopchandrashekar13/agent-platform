"""The YouTube studio's four-channel dashboard in the portal.

The studio on the laptop is played by the test: it sends a dashboard shaped like the real one
(yt-automation's GET /api/overview) with made-up videos, and collects ticks. Nothing here talks
to the network.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.models import AuditLog, StudioLink, StudioTick
from app.studio import snapshot as snap
from tests.conftest import register_and_login

CHANNELS = [
    {
        "slug": "the-unseen-years",
        "name": "The Unseen Years",
        "handle": "@theunseenyears",
        "made_in": "Studio",
        "external": False,
        "colour": ["#f2a600", "#c99400"],
        "font": "Fraunces",
        "per_week": 2,
        "paused": False,
        "reason": "On schedule",
        "next_due": "2026-12-19T03:00:00+00:00",
        "offline": False,
        "counts": {
            "in_production": 1,
            "upload": 1,
            "review": 0,
            "failed": 0,
            "out": 1,
            "idle": 0,
            "queued": 4,
            "on_youtube": 1,
            "public": 0,
        },
        "stages": [
            {"key": "research", "name": "Research", "count": 0},
            {"key": "render", "name": "Render", "count": 1},
        ],
        "synced": {
            "channel": "the-unseen-years",
            "channel_id": "UC" + "a" * 22,
            "source": "api",
            "fetched_at": "2026-12-18T10:30:00+00:00",
            "count": 3,
            "error": None,
        },
    },
    {
        "slug": "fatal-flaws",
        "name": "Fatal Flaws",
        "handle": "@fatalflawsdocs",
        "made_in": "Creator OS",
        "external": True,
        "colour": ["#257de0", "#4a8fec"],
        "offline": False,
        "counts": {"out": 1, "on_youtube": 1, "public": 1},
        "stages": [],
        "synced": None,
    },
]


def video(**over):
    base = {
        "key": "q7",
        "channel": "the-unseen-years",
        "title": "Dyson's 5,127 prototypes",
        "state": "upload",
        "state_name": "To upload",
        "where": "Finished, ready for you to upload",
        "stage": "upload",
        "stage_index": 7,
        "stage_name": "Upload",
        "links": [],
        "suggest": [],
        "ticked": False,
        "files": [{"label": "Video", "path": "C:\\Users\\me\\studio\\output\\dyson\\video.mp4"}],
        "meta": {
            "title": "Dyson's 5,127 prototypes",
            "description": "Sources: ...",
            "tags": "dyson, design",
        },
        "made_in": "Studio",
    }
    return {**base, **over}


def dashboard():
    return {
        "on": True,
        "creator_os": "online",
        "creator_url": "http://127.0.0.1:8000",
        "looking": False,
        "by_hand": True,
        "stages": [{"key": "research", "name": "Research"}, {"key": "upload", "name": "Upload"}],
        "states": [{"key": "upload", "name": "To upload"}, {"key": "out", "name": "On YouTube"}],
        "total": {"in_production": 1, "upload": 1, "out": 2, "on_youtube": 2, "public": 1},
        "channels": copy.deepcopy(CHANNELS),
        "videos": [
            video(),
            video(
                key="q3",
                title="Infosys: the offer",
                state="out",
                state_name="On YouTube",
                ticked=True,
                links=[
                    {
                        "kind": "Video",
                        "id": "abcdefghijk",
                        "privacy": "unlisted",
                        "watch": "javascript:alert(1)",
                        "studio": "https://evil.example/x",
                    }
                ],
                meta=None,
            ),
            video(
                key="ff-run1",
                channel="fatal-flaws",
                title="Mars Climate Orbiter",
                state="out",
                links=[{"kind": "Video", "id": "ZYXWVUTSRQP", "privacy": "public"}],
                external=True,
            ),
            video(key="q9", channel="a-channel-it-never-sent", title="dropped"),
            video(key="../../etc", title="bad key"),
        ],
        "to_upload": [{"slug": "the-unseen-years", "videos": []}],
    }


async def connect(client):
    headers, _ = await register_and_login(client)
    r = await client.post("/api/studio/key", headers=headers)
    assert r.status_code == 201, r.text
    return headers, {"Authorization": f"Bearer {r.json()['key']}"}, r.json()


async def test_nothing_connected_yet(client, auth):
    r = await client.get("/api/studio", headers=auth)
    assert r.status_code == 200
    assert r.json()["connected"] is False and r.json()["dashboard"] is None


async def test_the_page_needs_a_sign_in(client):
    assert (await client.get("/api/studio")).status_code == 401
    assert (await client.post("/api/studio/key")).status_code == 401
    assert (await client.post("/api/studio/ticks", json={"key": "q7"})).status_code == 401


async def test_key_is_shown_once_and_only_its_hash_is_kept(client, sessionmaker):
    headers, sync, made = await connect(client)
    key = made["key"]
    assert key.startswith("tfs_") and len(key) > 40 and made["key_hint"] == key[-4:]
    async with sessionmaker() as s:
        link = (await s.execute(select(StudioLink))).scalar_one()
        assert key not in (link.key_hash, link.key_hint) and len(link.key_hash) == 64
        actions = (await s.execute(select(AuditLog.action))).scalars().all()
        assert "studio.key_created" in actions
        assert all(key not in str(d) for d in (await s.execute(select(AuditLog.detail))).scalars())
    page = (await client.get("/api/studio", headers=headers)).json()
    assert page["connected"] and page["key_hint"] == key[-4:] and "key" not in page
    # A new key replaces the old one.
    r = await client.post("/api/studio/key", headers=headers)
    assert (await client.post("/api/studio/sync", headers=sync, json={})).status_code == 401
    new = {"Authorization": f"Bearer {r.json()['key']}"}
    assert (await client.post("/api/studio/sync", headers=new, json={})).status_code == 200


async def test_sync_refuses_wrong_keys_and_access_tokens(client):
    headers, _, _ = await connect(client)
    for h in ({}, {"Authorization": "Bearer tfs_not-a-real-key"}, headers):
        assert (await client.post("/api/studio/sync", headers=h, json={})).status_code == 401
    # and the sync key doesn't open the owner's pages
    _, sync, _ = await connect_second(client)
    assert (await client.get("/api/studio", headers=sync)).status_code == 401


async def connect_second(client):
    headers, _ = await register_and_login(client, email="second@example.com")
    r = await client.post("/api/studio/key", headers=headers)
    return headers, {"Authorization": f"Bearer {r.json()['key']}"}, r.json()


async def test_dashboard_is_cleaned_before_it_is_kept(client):
    headers, sync, _ = await connect(client)
    r = await client.post(
        "/api/studio/sync", headers=sync, json={"version": "test", "snapshot": dashboard()}
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"ticks": [], "every_seconds": 60}
    page = (await client.get("/api/studio", headers=headers)).json()
    assert page["stale"] is False and page["snapshot_at"]
    d = page["dashboard"]
    assert [c["slug"] for c in d["channels"]] == ["the-unseen-years", "fatal-flaws"]
    keys = [v["key"] for v in d["videos"]]
    assert keys == ["q7", "q3", "ff-run1"]  # unknown channel and bad key dropped
    text = str(d)
    assert "C:\\" not in text and "files" not in d["videos"][0] and "127.0.0.1" not in text
    # links are rebuilt from the checked id, never taken from the studio
    link = d["videos"][1]["links"][0]
    assert link == {
        "kind": "Video",
        "id": "abcdefghijk",
        "privacy": "unlisted",
        "watch": "https://www.youtube.com/watch?v=abcdefghijk",
        "studio": "https://studio.youtube.com/video/abcdefghijk/edit",
    }
    assert "javascript" not in text and "evil.example" not in text
    assert d["videos"][0]["meta"]["tags"] == "dyson, design"


async def test_a_snapshot_is_optional_and_bad_ones_are_refused(client):
    headers, sync, _ = await connect(client)
    await client.post("/api/studio/sync", headers=sync, json={"snapshot": dashboard()})
    r = await client.post("/api/studio/sync", headers=sync, json={"snapshot": {"channels": "nope"}})
    assert r.status_code == 422
    r = await client.post("/api/studio/sync", headers=sync, json={})
    assert r.status_code == 200
    assert (
        len((await client.get("/api/studio", headers=headers)).json()["dashboard"]["videos"]) == 3
    )


async def test_stale_when_the_laptop_has_been_quiet(client, sessionmaker):
    headers, sync, _ = await connect(client)
    await client.post("/api/studio/sync", headers=sync, json={"snapshot": dashboard()})
    async with sessionmaker() as s:
        await s.execute(
            update(StudioLink).values(last_sync_at=datetime.now(UTC) - timedelta(minutes=40))
        )
        await s.commit()
    page = (await client.get("/api/studio", headers=headers)).json()
    assert page["stale"] is True and page["dashboard"] is not None


async def test_mark_as_uploaded_goes_to_the_studio_and_back(client):
    headers, sync, _ = await connect(client)
    await client.post("/api/studio/sync", headers=sync, json={"snapshot": dashboard()})
    r = await client.post(
        "/api/studio/ticks",
        headers=headers,
        json={
            "key": "q7",
            "video": "https://youtu.be/abcdefghijk",
            "short": "youtube.com/shorts/ABCDEFGHIJK",
            "privacy": "unlisted",
        },
    )
    assert r.status_code == 201, r.text
    tick = r.json()
    assert (
        tick["status"] == "pending"
        and tick["video_id"] == "abcdefghijk"
        and tick["short_id"] == "ABCDEFGHIJK"
    )
    # A second tick for the same video replaces the one still waiting.
    r = await client.post(
        "/api/studio/ticks", headers=headers, json={"key": "q7", "video": "abcdefghijk"}
    )
    tick = r.json()
    page = (await client.get("/api/studio", headers=headers)).json()
    assert [t["id"] for t in page["ticks"]] == [tick["id"]]

    got = (await client.post("/api/studio/sync", headers=sync, json={})).json()["ticks"]
    assert got == [
        {
            "id": tick["id"],
            "action": "mark",
            "key": "q7",
            "channel": "the-unseen-years",
            "title": "Dyson's 5,127 prototypes",
            "video": "abcdefghijk",
            "short": None,
            "privacy": "public",
        }
    ]
    # Until the studio reports back, the tick is sent again.
    assert len((await client.post("/api/studio/sync", headers=sync, json={})).json()["ticks"]) == 1
    r = await client.post(
        "/api/studio/sync", headers=sync, json={"results": [{"id": tick["id"], "ok": True}]}
    )
    assert r.json()["ticks"] == []
    page = (await client.get("/api/studio", headers=headers)).json()
    assert page["ticks"][0]["status"] == "applied" and page["ticks"][0]["done_at"]


async def test_failed_ticks_show_the_studios_reason(client):
    headers, sync, _ = await connect(client)
    await client.post("/api/studio/sync", headers=sync, json={"snapshot": dashboard()})
    tick = (await client.post("/api/studio/ticks/undo", headers=headers, json={"key": "q3"})).json()
    assert tick["action"] == "undo"
    await client.post(
        "/api/studio/sync",
        headers=sync,
        json={
            "results": [
                {"id": tick["id"], "ok": False, "error": "That video wasn't marked as uploaded."}
            ]
        },
    )
    page = (await client.get("/api/studio", headers=headers)).json()
    assert page["ticks"][0]["status"] == "failed"
    assert page["ticks"][0]["error"] == "That video wasn't marked as uploaded."


async def test_ticks_are_checked_against_the_dashboard(client):
    headers, sync, _ = await connect(client)
    r = await client.post("/api/studio/ticks", headers=headers, json={"key": "q7"})
    assert r.status_code == 409  # nothing sent yet
    await client.post("/api/studio/sync", headers=sync, json={"snapshot": dashboard()})
    cases = [
        ({"key": "q404"}, 404),
        ({"key": "yt-abcdefghijk"}, 422),
        ({"key": "q7", "video": "https://evil.example/watch?v=abcdefghijk"}, 422),
        ({"key": "q7", "video": "https://www.youtube.com/channel/UCxyz"}, 422),
        ({"key": "q7", "privacy": "secret"}, 422),
    ]
    for body, code in cases:
        r = await client.post("/api/studio/ticks", headers=headers, json=body)
        assert r.status_code == code, (body, r.text)
    # Fatal Flaws is on YouTube and wasn't ticked: nothing to mark or undo
    assert (
        await client.post("/api/studio/ticks", headers=headers, json={"key": "ff-run1"})
    ).status_code == 409
    assert (
        await client.post("/api/studio/ticks/undo", headers=headers, json={"key": "q7"})
    ).status_code == 409


async def test_a_waiting_tick_can_be_taken_back(client):
    headers, sync, _ = await connect(client)
    await client.post("/api/studio/sync", headers=sync, json={"snapshot": dashboard()})
    tick = (await client.post("/api/studio/ticks", headers=headers, json={"key": "q7"})).json()
    assert (
        await client.delete(f"/api/studio/ticks/{tick['id']}", headers=headers)
    ).status_code == 204
    assert (await client.post("/api/studio/sync", headers=sync, json={})).json()["ticks"] == []
    assert (
        await client.delete(f"/api/studio/ticks/{tick['id']}", headers=headers)
    ).status_code == 409


async def test_owners_only_see_their_own_studio(client):
    headers, sync, _ = await connect(client)
    await client.post("/api/studio/sync", headers=sync, json={"snapshot": dashboard()})
    tick = (await client.post("/api/studio/ticks", headers=headers, json={"key": "q7"})).json()
    other, other_sync, _ = await connect_second(client)
    page = (await client.get("/api/studio", headers=other)).json()
    assert page["dashboard"] is None and page["ticks"] == []
    assert (await client.post("/api/studio/sync", headers=other_sync, json={})).json()[
        "ticks"
    ] == []
    assert (
        await client.delete(f"/api/studio/ticks/{tick['id']}", headers=other)
    ).status_code == 409
    r = await client.post(
        "/api/studio/sync", headers=other_sync, json={"results": [{"id": tick["id"], "ok": True}]}
    )
    assert r.status_code == 200
    page = (await client.get("/api/studio", headers=headers)).json()
    assert page["ticks"][0]["status"] == "pending"


async def test_disconnect_deletes_the_copy_and_stops_the_key(client, sessionmaker):
    headers, sync, _ = await connect(client)
    await client.post("/api/studio/sync", headers=sync, json={"snapshot": dashboard()})
    await client.post("/api/studio/ticks", headers=headers, json={"key": "q7"})
    assert (await client.delete("/api/studio/key", headers=headers)).status_code == 204
    assert (await client.post("/api/studio/sync", headers=sync, json={})).status_code == 401
    assert (await client.get("/api/studio", headers=headers)).json()["connected"] is False
    async with sessionmaker() as s:
        assert (await s.execute(select(StudioTick))).scalars().all() == []


async def test_old_finished_ticks_are_pruned(client):
    headers, sync, _ = await connect(client)
    await client.post("/api/studio/sync", headers=sync, json={"snapshot": dashboard()})
    for _ in range(55):
        tick = (await client.post("/api/studio/ticks", headers=headers, json={"key": "q7"})).json()
        await client.post(
            "/api/studio/sync", headers=sync, json={"results": [{"id": tick["id"], "ok": True}]}
        )
    page = (await client.get("/api/studio", headers=headers)).json()
    assert len(page["ticks"]) == 20  # the page shows the latest 20; 50 are kept


def test_link_reading_matches_the_studio():
    assert snap.video_id("https://www.youtube.com/watch?v=abcdefghijk&t=3") == "abcdefghijk"
    assert snap.video_id("https://studio.youtube.com/video/abcdefghijk/edit") == "abcdefghijk"
    assert snap.video_id("youtube.com/live/abcdefghijk") == "abcdefghijk"
    assert snap.video_id("  ") is None
    for bad in (
        "https://youtube.com.evil.example/watch?v=abcdefghijk",
        "abc",
        "https://youtube.com/",
    ):
        try:
            snap.video_id(bad)
        except snap.BadLink:
            continue
        raise AssertionError(bad)


def test_clean_keeps_counts_numeric_and_titles_short():
    raw = dashboard()
    raw["total"]["upload"] = "lots"
    raw["videos"][0]["title"] = "x" * 5000 + "\x00"
    raw["channels"][0]["colour"] = ["red; background:url(x)", "#c99400"]
    out = snap.clean(raw)
    assert out["total"]["upload"] == 0
    assert len(out["videos"][0]["title"]) == 300 and "\x00" not in out["videos"][0]["title"]
    assert out["channels"][0]["colour"] == ["#6b7b80", "#9aabb0"]
