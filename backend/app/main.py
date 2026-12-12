"""FastAPI application entry point."""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.agents.runtime import AgentRuntime
from app.api.routes import agents, auth, executions, models, overview
from app.core.config import get_settings
from app.core.db import dispose_engine, get_sessionmaker, init_engine
from app.core.logging import configure_logging, get_logger
from app.gateway.gateway import ModelGateway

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
    log.info(
        "app.started",
        environment=settings.environment,
        paid_calls_enabled=settings.paid_calls_enabled,
    )
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    app = FastAPI(title="TraceForge AI", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type"],
    )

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

    for r in (auth.router, agents.router, executions.router, models.router, overview.router):
        app.include_router(r, prefix="/api")
    return app


app = create_app()
