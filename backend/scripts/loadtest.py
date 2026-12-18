"""Load test for a local TraceForge server.

    python scripts/loadtest.py --base-url http://localhost:8000 --users 5 --concurrency 20

It registers throwaway users (loadtest-...@example.com), then:
1. hammers the dashboard's read endpoints for --duration seconds and reports latency per
   endpoint (p50/p95/p99), requests per second and errors;
2. starts --runs workflow runs of the "research-report" template, approves the final review
   step as the user would, and reports how long the runs took end to end.

Run the server with the demo model (the default) so no model is called, and with
TRACEFORGE_RATE_LIMIT_ENABLED=false, otherwise the per-user rate limit is what you measure.
It refuses to run against anything but localhost unless you pass --allow-remote, so it is not
pointed at a shared server by accident.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import secrets
import statistics
import time
from collections import defaultdict
from urllib.parse import urlparse

import httpx

READ_ENDPOINTS = [
    "/api/overview",
    "/api/agents",
    "/api/workflow-runs",
    "/api/workflows",
    "/api/approvals",
    "/api/notifications",
    "/api/costs/overview",
    "/api/usage/summary",
    "/api/knowledge",
    "/api/tool-calls",
    "/api/audit",
    "/api/videos",
]
TERMINAL = {"succeeded", "failed", "cancelled"}


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = min(len(ordered) - 1, max(0, round(p / 100 * (len(ordered) - 1))))
    return ordered[k]


async def make_user(client: httpx.AsyncClient) -> dict:
    email = f"loadtest-{secrets.token_hex(4)}@example.com"
    password = secrets.token_urlsafe(16)
    r = await client.post("/api/auth/register", json={"email": email, "password": password})
    r.raise_for_status()
    r = await client.post("/api/auth/login", json={"email": email, "password": password})
    r.raise_for_status()
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    for i in range(5):
        await client.post(
            "/api/knowledge",
            headers=headers,
            json={"title": f"Load test note {i}", "content": "Sample text for search. " * 20},
        )
    r = await client.post("/api/workflow-templates/research-report/install", headers=headers)
    r.raise_for_status()
    return {"headers": headers, "workflow": r.json()["id"]}


async def read_phase(client, users, concurrency: int, duration: float) -> dict:
    latencies: dict[str, list[float]] = defaultdict(list)
    errors: dict[str, int] = defaultdict(int)
    deadline = time.perf_counter() + duration

    async def worker() -> None:
        while time.perf_counter() < deadline:
            user = random.choice(users)  # noqa: S311 - not security related
            path = random.choice(READ_ENDPOINTS)  # noqa: S311
            started = time.perf_counter()
            try:
                r = await client.get(path, headers=user["headers"])
                ok = r.status_code == 200
            except httpx.HTTPError:
                ok = False
            latencies[path].append((time.perf_counter() - started) * 1000)
            if not ok:
                errors[path] += 1

    started = time.perf_counter()
    await asyncio.gather(*(worker() for _ in range(concurrency)))
    elapsed = time.perf_counter() - started
    total = sum(len(v) for v in latencies.values())
    every = [x for v in latencies.values() for x in v]
    return {
        "requests": total,
        "requests_per_second": round(total / elapsed, 1),
        "errors": sum(errors.values()),
        "p50_ms": round(pct(every, 50), 1),
        "p95_ms": round(pct(every, 95), 1),
        "p99_ms": round(pct(every, 99), 1),
        "by_endpoint": {
            path: {
                "n": len(v),
                "p50_ms": round(pct(v, 50), 1),
                "p95_ms": round(pct(v, 95), 1),
                "errors": errors.get(path, 0),
            }
            for path, v in sorted(latencies.items())
        },
    }


async def workflow_phase(client, users, runs: int, limit_seconds: float) -> dict:
    started_at: dict[str, float] = {}
    owner: dict[str, dict] = {}
    t0 = time.perf_counter()
    for i in range(runs):
        user = users[i % len(users)]
        r = await client.post(
            f"/api/workflows/{user['workflow']}/runs",
            headers=user["headers"],
            json={"objective": f"Load test topic {i}"},
        )
        r.raise_for_status()
        run_id = r.json()["id"]
        started_at[run_id] = time.perf_counter()
        owner[run_id] = user
    finished: dict[str, tuple[str, float]] = {}
    while len(finished) < runs and time.perf_counter() - t0 < limit_seconds:
        await asyncio.sleep(0.5)
        for user in users:
            pending = (
                await client.get(
                    "/api/approvals", headers=user["headers"], params={"status": "pending"}
                )
            ).json()
            for a in pending:
                if a.get("run_id") in owner and a["kind"] == "step_output":
                    await client.post(
                        f"/api/approvals/{a['id']}/approve", headers=user["headers"], json={}
                    )
        for run_id, user in owner.items():
            if run_id in finished:
                continue
            status = (
                await client.get(f"/api/workflow-runs/{run_id}", headers=user["headers"])
            ).json()["status"]
            if status in TERMINAL:
                finished[run_id] = (status, time.perf_counter() - started_at[run_id])
    elapsed = time.perf_counter() - t0
    durations = [d for _, d in finished.values()]
    statuses: dict[str, int] = defaultdict(int)
    for s, _ in finished.values():
        statuses[s] += 1
    return {
        "runs": runs,
        "finished": len(finished),
        "statuses": dict(statuses),
        "wall_seconds": round(elapsed, 1),
        "runs_per_minute": round(len(finished) / elapsed * 60, 1) if elapsed else 0,
        "run_seconds_p50": round(statistics.median(durations), 2) if durations else None,
        "run_seconds_max": round(max(durations), 2) if durations else None,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--users", type=int, default=5)
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument("--duration", type=float, default=20.0)
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--run-timeout", type=float, default=300.0)
    parser.add_argument("--allow-remote", action="store_true")
    args = parser.parse_args()

    host = urlparse(args.base_url).hostname
    if host not in ("localhost", "127.0.0.1", "::1") and not args.allow_remote:
        raise SystemExit("Refusing to load test a non-local server without --allow-remote")

    limits = httpx.Limits(max_connections=args.concurrency + 5)
    async with httpx.AsyncClient(base_url=args.base_url, timeout=30, limits=limits) as client:
        users = [await make_user(client) for _ in range(args.users)]
        reads = await read_phase(client, users, args.concurrency, args.duration)
        flows = await workflow_phase(client, users, args.runs, args.run_timeout)
    print(json.dumps({"reads": reads, "workflows": flows}, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
