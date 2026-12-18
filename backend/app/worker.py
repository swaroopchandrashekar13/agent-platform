"""Standalone workflow worker: `python -m app.worker`.

Use it to run workers in separate processes or containers (set TRACEFORGE_WORKER_ENABLED=false
on the API so it only enqueues). Any number of workers can share the queue.
"""

from __future__ import annotations

import asyncio
import signal

from app.agents.runtime import AgentRuntime
from app.core.config import get_settings
from app.core.db import dispose_engine, get_sessionmaker, init_engine
from app.core.logging import configure_logging
from app.core.preflight import enforce_production_settings
from app.core.telemetry import setup_telemetry
from app.gateway.gateway import ModelGateway
from app.orchestrator.checkpoint import Checkpointer
from app.orchestrator.engine import WorkflowEngine
from app.orchestrator.worker import WorkflowWorker


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    enforce_production_settings(settings)
    db_engine = init_engine(settings.database_url)
    setup_telemetry(settings, engine=db_engine)
    sessionmaker = get_sessionmaker()
    gateway = ModelGateway.from_settings(settings, sessionmaker)
    checkpointer = Checkpointer(settings.database_url)
    saver = await checkpointer.open()
    engine = WorkflowEngine(
        sessionmaker,
        AgentRuntime(gateway),
        saver,
        retry_backoff_seconds=settings.step_retry_backoff_seconds,
    )
    worker = WorkflowWorker(
        sessionmaker,
        engine,
        lease_seconds=settings.worker_lease_seconds,
        poll_seconds=settings.worker_poll_seconds,
        concurrency=settings.worker_concurrency,
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    try:
        await worker.run_forever(stop)
    finally:
        await checkpointer.close()
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
