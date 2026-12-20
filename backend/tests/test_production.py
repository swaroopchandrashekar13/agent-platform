from uuid import uuid4

from tests.test_studio_sync import connect, dashboard


async def test_production_private_grant_and_reconciliation(client):
    owner, sync, _ = await connect(client)
    path = "/api/studio/production"

    async def report(reports=None):
        response = await client.post(
            "/api/studio/sync",
            headers=sync,
            json={"snapshot": dashboard(), "production": reports or []},
        )
        assert response.status_code == 200, response.text
        return response.json()["production"]["jobs"]

    async def send(action, status=200, **fields):
        response = await client.post(path, headers=owner, json={"action": action, **fields})
        assert response.status_code == status, response.text
        return response.json()

    assert not await report()
    assert (await client.post(path, headers=sync, json={"action": "pause"})).status_code == 401
    await send("preferences", 422, preferences={"codex_model": "--exec"})
    brief = {"id": str(uuid4()), "channel": "the-unseen-years", "topic": "Test production"}
    await send("create", **brief)
    await send("create", **brief)
    await send("preferences", preferences={"primary": "claude"})
    jobs = await report()
    assert len(jobs) == 1 and jobs[0]["routing"]["primary"] == "codex"
    package = {
        "key": "main",
        "title": "Test",
        "format": "long",
        "digest": "a" * 64,
        "channel_id": "UC" + "a" * 22,
    }
    reports = [{"id": brief["id"], "stage": "Review", "state": "review", "packages": [package]}]
    await report(reports)
    grant = {"key": "main", "id": brief["id"], "digest": package["digest"]}
    await send("approve", 409, **grant)
    grant.update(made_for_kids=False, altered_content=True)
    await send("approve", 422, privacy="public", **grant)
    await send("approve", **grant)
    assert (await report(reports))[0]["approvals"]["main"]["altered_content"]
    package["digest"] = "b" * 64
    assert not (await report(reports))[0]["approvals"]
    await send("approve", 409, **grant)
    await send("pause")
    await send("approve", 409, **{**grant, "digest": package["digest"]})
    await send("resume")
    await send("cancel", id=brief["id"])
    assert not await report(reports)
