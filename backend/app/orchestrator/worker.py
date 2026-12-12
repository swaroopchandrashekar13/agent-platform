"""Task queue workers.

The queue is the `workflow_runs` table. Workers claim runs with
`SELECT ... FOR UPDATE SKIP LOCKED`, so any number of workers (in one process or many) can
share it without a message broker. A claimed run carries a lease that the worker renews while
it works. If a worker dies, its lease expires and another worker reclaims the run, and the
engine resumes it from its last checkpoint.
"""

from __future__ import annotations

import asyncio
import os
import socket
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.models import RunStatus, WorkflowRun
from app.orchestrator.engine import WorkflowEngine
from app.orchestrator.events import add_event

log = get_logger(__name__)

MAX_CLAIMS = 5  # give up on a run that keeps killing workers


def default_worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"


class WorkflowWorker:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        engine: WorkflowEngine,
        *,
        worker_id: str | None = None,
        lease_seconds: float = 120.0,
        poll_seconds: float = 1.0,
        concurrency: int = 2,
    ) -> None:
        self.sessionmaker = sessionmaker
        self.engine = engine
        self.worker_id = worker_id or default_worker_id()
        self.lease_seconds = lease_seconds
        self.poll_seconds = poll_seconds
        self.concurrency = max(1, concurrency)

    async def claim(self) -> uuid.UUID | None:
        """Claim the next queued run, or a running run whose worker's lease expired."""
        now = datetime.now(UTC)
        async with self.sessionmaker() as session, session.begin():
            run = (
                await session.execute(
                    select(WorkflowRun)
                    .where(
                        or_(
                            WorkflowRun.status == RunStatus.queued,
                            (WorkflowRun.status == RunStatus.running)
                            & (WorkflowRun.lease_expires_at < now),
                        )
                    )
                    .order_by(WorkflowRun.priority.desc(), WorkflowRun.created_at)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
            ).scalar_one_or_none()
            if run is None:
                return None
            recovering = run.status == RunStatus.running
            if run.claims >= MAX_CLAIMS:
                run.status = RunStatus.failed
                run.error = f"Gave up after {MAX_CLAIMS} interrupted attempts."
                run.completed_at = now
                run.lease_expires_at = None
                add_event(session, run.id, "run.abandoned", run.error, level="error")
                return None
            previous = run.worker_id
            run.status = RunStatus.running
            run.worker_id = self.worker_id
            run.claims += 1
            run.lease_expires_at = now + timedelta(seconds=self.lease_seconds)
            run.started_at = run.started_at or now
            if recovering:
                add_event(
                    session,
                    run.id,
                    "run.recovered",
                    f"Worker {previous} stopped responding; {self.worker_id} took over.",
                    level="warning",
                )
            else:
                add_event(session, run.id, "run.claimed", f"Picked up by worker {self.worker_id}.")
            return run.id

    async def _heartbeat(self, run_id: uuid.UUID) -> None:
        while True:
            await asyncio.sleep(self.lease_seconds / 3)
            async with self.sessionmaker() as session, session.begin():
                await session.execute(
                    update(WorkflowRun)
                    .where(
                        WorkflowRun.id == run_id,
                        WorkflowRun.worker_id == self.worker_id,
                        WorkflowRun.status == RunStatus.running,
                    )
                    .values(
                        lease_expires_at=datetime.now(UTC) + timedelta(seconds=self.lease_seconds)
                    )
                )

    async def process(self, run_id: uuid.UUID) -> str:
        beat = asyncio.create_task(self._heartbeat(run_id))
        try:
            return await self.engine.execute(run_id)
        except asyncio.CancelledError:
            raise  # shutdown: leave the lease to expire so another worker recovers the run
        except Exception as exc:
            log.exception("workflow.run_crashed", run_id=str(run_id))
            async with self.sessionmaker() as session, session.begin():
                run = await session.get(WorkflowRun, run_id)
                if run is not None and run.status == RunStatus.running:
                    run.status = RunStatus.failed
                    run.error = f"Internal error: {exc.__class__.__name__}: {exc}"[:2000]
                    run.completed_at = datetime.now(UTC)
                    run.lease_expires_at = None
                    add_event(session, run_id, "run.crashed", run.error, level="error")
            return RunStatus.failed
        finally:
            beat.cancel()

    async def run_once(self) -> str | None:
        run_id = await self.claim()
        if run_id is None:
            return None
        return await self.process(run_id)

    async def drain(self) -> int:
        """Process runs until the queue is empty (used by tests and the CLI)."""
        count = 0
        while await self.run_once() is not None:
            count += 1
        return count

    async def run_forever(self, stop: asyncio.Event) -> None:
        log.info("worker.started", worker_id=self.worker_id, concurrency=self.concurrency)
        slots = asyncio.Semaphore(self.concurrency)
        tasks: set[asyncio.Task] = set()
        try:
            while not stop.is_set():
                await slots.acquire()
                try:
                    run_id = await self.claim()
                except Exception:
                    log.exception("worker.claim_failed")
                    run_id = None
                if run_id is None:
                    slots.release()
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=self.poll_seconds)
                    except TimeoutError:
                        pass
                    continue
                task = asyncio.create_task(self.process(run_id))
                tasks.add(task)
                task.add_done_callback(lambda t: (tasks.discard(t), slots.release()))
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            log.info("worker.stopped", worker_id=self.worker_id)
