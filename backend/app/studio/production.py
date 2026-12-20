"""Owner commands and the narrow report format accepted from one linked laptop."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool

Slug = Literal["the-unseen-years", "hard-light", "fortune-and-folly", "fatal-flaws"]
Model = Annotated[str, Field(pattern=r"^([a-zA-Z0-9][a-zA-Z0-9_.-]{0,63})?$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Key = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Preferences(Strict):
    primary: Literal["codex", "claude"] = "codex"
    mode: Literal["split", "fallback", "single"] = "split"
    codex_model: Model = ""
    claude_model: Model = ""


class Package(Strict):
    key: Key
    title: str = Field(min_length=1, max_length=200)
    format: Literal["long", "short"]
    digest: Digest
    channel_id: str = Field(pattern=r"^UC[A-Za-z0-9_-]{22}$")
    youtube_id: str | None = Field(None, pattern=r"^[A-Za-z0-9_-]{11}$")


class Report(Strict):
    id: UUID
    state: Literal["writing", "rendering", "review", "blocked", "complete", "uploading"]
    stage: str = Field(max_length=180)
    project: str | None = Field(None, pattern=r"^[a-zA-Z0-9_-]{1,100}$")
    packages: list[Package] = Field(default_factory=list, max_length=8)


class Command(Strict):
    action: Literal["preferences", "create", "approve", "pause", "resume", "cancel", "revoke"]
    preferences: Preferences | None = None
    id: UUID | None = None
    channel: Slug | None = None
    topic: str | None = Field(None, min_length=3, max_length=150)
    angle: str = Field("", max_length=300)
    key: Key | None = None
    digest: Digest | None = None
    made_for_kids: StrictBool | None = None
    altered_content: StrictBool | None = None


def read(link, now: datetime) -> dict:
    data = copy.deepcopy(
        link.production or {"preferences": Preferences().model_dump(), "paused": False, "jobs": []}
    )
    for job in data["jobs"]:
        job["approvals"] = {
            k: v for k, v in job["approvals"].items() if v["expires"] > now.timestamp()
        }
    return data


def require(condition, reason):
    if not condition:
        raise HTTPException(status_code=409, detail=reason)


def command(link, c: Command, now: datetime) -> dict:
    data = read(link, now)
    jobs = data["jobs"]
    job = next((j for j in jobs if j["id"] == str(c.id)), None)
    if c.action == "preferences":
        require(c.preferences, "Choose a model route.")
        data["preferences"] = c.preferences.model_dump()
    elif c.action in ("pause", "resume"):
        data["paused"] = c.action == "pause"
        if data["paused"]:
            for j in jobs:
                j["approvals"] = {}
    elif c.action == "create":
        require(c.topic and c.id and c.channel, "Select a channel and enter a topic.")
        brief = {"topic": c.topic, "channel": c.channel, "angle": c.angle}
        if job:
            require(all(job[k] == v for k, v in brief.items()), "Request ID already used.")
            return data
        channels = (link.snapshot or {}).get("channels", [])
        require(
            any(x["slug"] == c.channel and not x.get("paused") for x in channels),
            "This channel is paused or unavailable.",
        )
        require(not data["paused"], "Production is paused.")
        active = [j for j in jobs if j["state"] not in ("cancelled", "complete")]
        require(len(active) < 20, "Finish or cancel a job before adding another.")
        require(
            not any(
                j["channel"] == c.channel and j["topic"].casefold() == c.topic.casefold()
                for j in active
            ),
            "That topic is already in production.",
        )
        jobs.insert(
            0,
            dict(
                brief,
                id=str(c.id),
                routing=data["preferences"],
                created=now.isoformat(),
                state="queued",
                stage="Waiting for laptop",
                packages=[],
                approvals={},
            ),
        )
        data["jobs"] = [
            j for i, j in enumerate(jobs) if i < 30 or j["state"] not in ("cancelled", "complete")
        ]
    else:
        require(
            job and job["state"] not in ("cancelled", "complete"), "This job is no longer active."
        )
        if c.action == "cancel":
            job.update(state="cancelled", stage="Stopped at next sync", approvals={})
        elif c.action == "revoke":
            job["approvals"].pop(c.key, None)
        else:
            require(
                not data["paused"] and job["state"] == "review",
                "Wait for the laptop to finish this video.",
            )
            require(data.get("seen", 0) > now.timestamp() - 180, "Wait for a fresh laptop sync.")
            require(
                c.made_for_kids is not None and c.altered_content is not None,
                "Confirm audience and disclosure.",
            )
            require(
                any(
                    p["key"] == c.key and p["digest"] == c.digest and not p["youtube_id"]
                    for p in job["packages"]
                ),
                "The reviewed package has changed. Review it again.",
            )
            job["approvals"][c.key] = {
                "digest": c.digest,
                "made_for_kids": c.made_for_kids,
                "altered_content": c.altered_content,
                "expires": int((now + timedelta(minutes=15)).timestamp()),
            }
    link.production = data
    return data


def reconcile(link, reports: list[Report], now: datetime) -> dict:
    data = read(link, now)
    data["seen"] = int(now.timestamp())
    by_id = {str(r.id): r for r in reports}
    for job in data["jobs"]:
        r = by_id.get(job["id"])
        if not r or job["state"] in ("cancelled", "complete"):
            continue
        packages = [p.model_dump() for p in r.packages]
        require(len({p.key for p in r.packages}) == len(packages), "Duplicate package.")
        job.update(state=r.state, stage=r.stage, project=r.project, packages=packages)
        job["approvals"] = {
            p.key: job["approvals"][p.key]
            for p in r.packages
            if not p.youtube_id
            and job["approvals"].get(p.key, {}).get("digest") == p.digest
            and r.state == "review"
        }
    link.production = data
    return {
        "paused": data["paused"],
        "jobs": [j for j in data["jobs"] if j["state"] not in ("complete", "cancelled")],
    }
