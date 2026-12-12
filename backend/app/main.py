"""FastAPI application entry point."""

from __future__ import annotations

import asyncio
import time
import uuid
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.agents.runtime import AgentRuntime
from app.api.routes import (
    agents,
    auth,
    control,
    costs,
    executions,
    live,
    media,
    models,
    overview,
    security,
    workflows,
    workspace,
)
from app.core.config import get_settings
from app.core.db import dispose_engine, get_sessionmaker, init_engine
from app.core.logging import configure_logging, get_logger
from app.gateway.gateway import ModelGateway
from app.orchestrator.checkpoint import Checkpointer
from app.orchestrator.engine import WorkflowEngine
from app.orchestrator.worker import WorkflowWorker
from app.security import middleware as security_middleware
from app.security.ratelimit import RateLimiter
from app.tools.gate import ToolGate
from app.tools.registry import get_registry

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.resolved_jwt_secret()  # fail fast in production without a secret
    if settings.jwt_secret is None:
        log.warning("auth.ephemeral_jwt_secret", hint="set TRACEFORGE_JWT_SECRET")
    init_engine(settings.database_url)
    gateway = ModelGateway.from_settings(settings, get_sessionmaker())
    app.state.gateway = gateway
    app.state.runtime = AgentRuntime(gateway)
    checkpointer = Checkpointer(settings.database_url)
    saver = await checkpointer.open()
    engine = WorkflowEngine(
        get_sessionmaker(),
        app.state.runtime,
        saver,
        retry_backoff_seconds=settings.step_retry_backoff_seconds,
        tool_gate=ToolGate(get_registry(), app.state.limiter),
    )
    app.state.workflow_engine = engine
    stop = asyncio.Event()
    worker_task = None
    if settings.worker_enabled:
        worker = WorkflowWorker(
            get_sessionmaker(),
            engine,
            lease_seconds=settings.worker_lease_seconds,
            poll_seconds=settings.worker_poll_seconds,
            concurrency=settings.worker_concurrency,
        )
        worker_task = asyncio.create_task(worker.run_forever(stop))
    log.info(
        "app.started",
        environment=settings.environment,
        paid_calls_enabled=settings.paid_calls_enabled,
        worker_enabled=settings.worker_enabled,
    )
    yield
    stop.set()
    if worker_task is not None:
        await worker_task
    await checkpointer.close()
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    app = FastAPI(title="TraceForge AI", version="0.5.0", lifespan=lifespan)
    app.state.limiter = RateLimiter()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type"],
    )
    security_middleware.install(app)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        structlog.contextvars.bind_contextvars(request_id=request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            structlog.contextvars.unbind_contextvars("request_id")
        response.headers["x-request-id"] = request_id
        log.info(
            "http.request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            duration_ms=int((time.perf_counter() - started) * 1000),
            request_id=request_id,
        )
        return response

    for r in (
        auth.router,
        agents.router,
        executions.router,
        models.router,
        overview.router,
        workflows.router,
        control.router,
        costs.router,
        security.router,
        live.router,
        workspace.router,
        media.router,
    ):
        app.include_router(r, prefix="/api")
    return app


app = create_app()
