"""Phase 6: production settings guard, health checks, telemetry and request hardening."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.core import preflight, telemetry
from app.core.config import Settings
from app.core.logging import add_trace_context
from app.security.audit import client_ip
from tests.test_phase4_workflows import (  # noqa: F401 - pytest fixtures
    approve_pending,
    detail,
    gateway,
    install,
    provider,
    registry,
    start,
    web,
    worker,
)

GOOD = {
    "environment": "production",
    "jwt_secret": "x" * 48,
    "secrets_key": Fernet.generate_key().decode(),
    "database_url": "postgresql+asyncpg://traceforge:Strong0Password@db:5432/traceforge",
    "cors_origins": ["https://traceforge.example.com"],
    "frontend_base_url": "https://traceforge.example.com",
    "demo_provider_enabled": False,
    "allow_registration": False,
}


def make_settings(**overrides) -> Settings:
    return Settings(_env_file=None, **{**GOOD, **overrides})


# ---------- production settings ----------


def test_safe_production_settings_have_no_problems():
    errors, warnings = make_settings().production_problems()
    assert errors == [] and warnings == []
    preflight.enforce_production_settings(make_settings())  # does not raise
    assert make_settings().api_docs_enabled is False
    assert make_settings(environment="development").api_docs_enabled is True
    assert make_settings(expose_api_docs=True).api_docs_enabled is True


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"jwt_secret": None}, "TRACEFORGE_JWT_SECRET"),
        ({"jwt_secret": "short"}, "TRACEFORGE_JWT_SECRET"),
        ({"secrets_key": None}, "TRACEFORGE_SECRETS_KEY"),
        (
            {"database_url": "postgresql+asyncpg://traceforge:traceforge@db/traceforge"},
            "development password",
        ),
        ({"cors_origins": ["*"]}, "TRACEFORGE_CORS_ORIGINS"),
        ({"cors_origins": ["http://traceforge.example.com"]}, "TRACEFORGE_CORS_ORIGINS"),
        ({"cookie_secure": False}, "TRACEFORGE_COOKIE_SECURE"),
        ({"frontend_base_url": "http://x.example"}, "TRACEFORGE_FRONTEND_BASE_URL"),
        (
            {"youtube_client_id": "id", "youtube_redirect_uri": "http://x/cb"},
            "TRACEFORGE_YOUTUBE_REDIRECT_URI",
        ),
    ],
)
def test_unsafe_production_settings_stop_startup(overrides, fragment):
    settings = make_settings(**overrides)
    errors, _ = settings.production_problems()
    assert any(fragment in e for e in errors), errors
    with pytest.raises(RuntimeError, match="Unsafe production settings"):
        preflight.enforce_production_settings(settings)
    # Messages name the setting but never repeat a secret value.
    assert "x" * 48 not in " ".join(errors)


def test_development_settings_are_not_checked():
    preflight.enforce_production_settings(Settings(_env_file=None, environment="development"))


def test_production_warnings_do_not_stop_startup():
    settings = make_settings(demo_provider_enabled=True, allow_registration=True)
    errors, warnings = settings.production_problems()
    assert errors == [] and len(warnings) == 2
    preflight.enforce_production_settings(settings)


# ---------- health checks ----------


async def test_liveness_and_readiness(client):
    from app.main import app

    app.state.worker_task = None  # an earlier test may have run and stopped the app's worker
    r = await client.get("/api/health/live")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    r = await client.get("/api/health/ready")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ready"
    assert body["checks"]["database"] and body["checks"]["migrations"]
    assert body["checks"]["media_storage"]
    # The public endpoint gives check names and results only, no details.
    assert set(body) == {"status", "checks"}
    assert all(isinstance(v, bool) for v in body["checks"].values())


async def test_readiness_fails_when_migrations_are_behind(client, monkeypatch):
    monkeypatch.setattr(preflight, "migration_head", lambda: "9999_future")
    r = await client.get("/api/health/ready")
    assert r.status_code == 503
    assert r.json()["checks"]["migrations"] is False


async def test_readiness_reports_a_stopped_worker(client):
    from app.main import app

    done = SimpleNamespace(done=lambda: True)
    app.state.worker_task = done
    try:
        r = await client.get("/api/health/ready")
    finally:
        app.state.worker_task = None
    assert r.status_code == 503 and r.json()["checks"]["worker"] is False


async def test_health_checks_are_not_rate_limited(client, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "rate_limit_per_minute", 3)
    for _ in range(10):
        assert (await client.get("/api/health/live")).status_code == 200
    statuses = [(await client.get("/api/agents")).status_code for _ in range(5)]
    assert 429 in statuses


async def test_preflight_reports_ready(engine):
    result = await preflight.run_preflight(engine)
    assert result["status"] == "ready", result
    report = preflight.format_report(result)
    assert "[ok  ] database" in report and report.endswith("preflight: ready")


# ---------- request hardening ----------


async def test_request_ids_are_kept_only_when_plain(client):
    r = await client.get("/api/health/live", headers={"x-request-id": "abc-123.DEF_4"})
    assert r.headers["x-request-id"] == "abc-123.DEF_4"
    for bad in ("a" * 65, "id with spaces", 'x"}{"level":"error'):
        r = await client.get("/api/health/live", headers={"x-request-id": bad})
        assert r.headers["x-request-id"] != bad
        assert len(r.headers["x-request-id"]) == 32


def fake_request(forwarded: str | None, peer="10.0.0.9"):
    headers = {"x-forwarded-for": forwarded} if forwarded is not None else {}
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host=peer))


def test_client_ip_ignores_addresses_the_client_wrote(monkeypatch):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "trust_proxy_headers", True)
    monkeypatch.setattr(settings, "proxy_hops", 1)
    # The client forged the first entry; the proxy appended the real address last.
    assert client_ip(fake_request("6.6.6.6, 203.0.113.7")) == "203.0.113.7"
    assert client_ip(fake_request("203.0.113.7")) == "203.0.113.7"
    monkeypatch.setattr(settings, "proxy_hops", 2)
    assert client_ip(fake_request("6.6.6.6, 198.51.100.4, 10.0.0.2")) == "198.51.100.4"
    # Fewer entries than proxies means the header is not trustworthy: use the peer address.
    assert client_ip(fake_request("198.51.100.4")) == "10.0.0.9"
    monkeypatch.setattr(settings, "trust_proxy_headers", False)
    assert client_ip(fake_request("6.6.6.6, 203.0.113.7")) == "10.0.0.9"


# ---------- telemetry ----------


@pytest.fixture(scope="module")
def otel():
    """Install an in-memory OpenTelemetry SDK for this module's tests."""
    spans = InMemorySpanExporter()
    tracer_provider = TracerProvider()
    tracer_provider.add_span_processor(SimpleSpanProcessor(spans))
    trace.set_tracer_provider(tracer_provider)
    reader = InMemoryMetricReader()
    metrics.set_meter_provider(MeterProvider(metric_readers=[reader]))
    return SimpleNamespace(spans=spans, reader=reader)


def metric_points(reader) -> dict[str, list]:
    out: dict[str, list] = {}
    data = reader.get_metrics_data()
    for rm in data.resource_metrics if data else []:
        for sm in rm.scope_metrics:
            for m in sm.metrics:
                out.setdefault(m.name, []).extend(m.data.data_points)
    return out


async def test_workflow_run_is_traced_without_content(otel, client, auth, worker, web):  # noqa: F811
    otel.spans.clear()
    secret_note = "Hallucinations drop with retrieval checks."
    objective = "How to reduce hallucinations in retrieval systems"
    r = await client.post(
        "/api/knowledge", headers=auth, json={"title": "My RAG notes", "content": secret_note}
    )
    assert r.status_code == 201
    wf = await install(client, auth, "ai-research-assistant")
    run = await start(client, auth, wf["id"], objective)
    await approve_pending(client, auth, worker, run["id"])
    assert (await detail(client, auth, run["id"]))["status"] == "succeeded"

    spans = otel.spans.get_finished_spans()
    names = {s.name for s in spans}
    assert {"workflow.execute", "workflow.step", "gateway.complete", "tool.call"} <= names

    run_spans = [
        s
        for s in spans
        if s.name == "workflow.execute" and s.attributes.get("traceforge.run.id") == run["id"]
    ]
    assert run_spans and run_spans[-1].attributes["traceforge.run.status"] == "succeeded"

    # Model and tool spans sit inside the step that made them, in the same trace.
    by_id = {s.context.span_id: s for s in spans}
    model = next(s for s in spans if s.name == "gateway.complete")
    parent = by_id[model.parent.span_id]
    assert parent.name == "workflow.step"
    assert model.attributes["gen_ai.usage.input_tokens"] > 0
    assert model.attributes["traceforge.outcome"] == "ok"
    tool = next(
        s
        for s in spans
        if s.name == "tool.call" and s.attributes["traceforge.tool.name"] == "kb.search"
    )
    assert tool.attributes["traceforge.tool.outcome"] == "succeeded"
    assert by_id[tool.parent.span_id].name == "workflow.step"

    # No prompt, objective, note or output text ends up in telemetry.
    for s in spans:
        for value in s.attributes.values():
            text = str(value)
            assert objective not in text and secret_note not in text

    points = metric_points(otel.reader)
    assert sum(p.value for p in points["traceforge.model.calls"]) >= 1
    assert any(
        p.attributes.get("status") == "succeeded" for p in points["traceforge.workflow.runs"]
    )
    assert any(p.attributes.get("tool") == "kb.search" for p in points["traceforge.tool.calls"])
    assert sum(p.count for p in points["traceforge.workflow.step.duration"]) >= 1


async def test_denied_tool_call_marks_the_span_as_an_error(otel, client, auth, worker):  # noqa: F811
    otel.spans.clear()
    wf = await install(client, auth, "ai-research-assistant")
    # Switch kb.search off for the deployment while this run happens.
    from app.tools.registry import get_registry

    reg = get_registry()
    tool = reg._tools["kb.search"]
    try:
        tool.enabled, tool.disabled_reason = False, "turned off for this test"
        await start(client, auth, wf["id"], "anything")
        await worker.drain()
    finally:
        tool.enabled, tool.disabled_reason = True, None
    denied = [
        s
        for s in otel.spans.get_finished_spans()
        if s.name == "tool.call" and s.attributes["traceforge.tool.outcome"] == "denied"
    ]
    assert denied and denied[0].status.status_code == trace.StatusCode.ERROR


def test_telemetry_drops_content_attributes():
    cleaned = telemetry._clean(
        {"gen_ai.prompt": "hi", "traceforge.output": "x", "args": {}, "model": "m", "n": 3}
    )
    assert cleaned == {"model": "m", "n": 3}


def test_telemetry_is_off_unless_enabled():
    assert telemetry.setup_telemetry(Settings(_env_file=None)) is False


def test_log_lines_carry_the_trace_id(otel):
    with telemetry.span("unit.test") as current:
        event = add_trace_context(None, "info", {"event": "x"})
    assert event["trace_id"] == format(current.get_span_context().trace_id, "032x")
    assert add_trace_context(None, "info", {"event": "y"}) == {"event": "y"}


async def test_secrets_in_query_strings_stay_out_of_http_spans(otel):
    """Signed media links, OAuth codes and ?key= API keys must not reach telemetry."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    import httpx
    from fastapi import FastAPI
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    otel.spans.clear()
    secret = "SECRET-token-value-123"

    mini = FastAPI()

    @mini.get("/api/media/files/{asset_id}")
    async def media(asset_id: str) -> dict:
        return {"ok": asset_id}

    FastAPIInstrumentor.instrument_app(mini, server_request_hook=telemetry.server_request_hook)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mini), base_url="http://test"
    ) as c:
        assert (await c.get(f"/api/media/files/a1?token={secret}&code={secret}")).status_code == 200

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/youtube/v3/search?key={secret}&q=x"
    telemetry.instrument()
    try:
        with httpx.Client() as c:
            assert c.get(url).status_code == 200
        async with httpx.AsyncClient() as c:
            assert (await c.get(url)).status_code == 200
    finally:
        server.shutdown()

    spans = otel.spans.get_finished_spans()
    client_spans = [s for s in spans if "/youtube/v3/search" in str(s.attributes)]
    assert len(client_spans) >= 2, [s.name for s in spans]
    assert any("/api/media/files" in str(s.attributes) for s in spans)
    for s in spans:
        assert secret not in str(s.attributes), (s.name, dict(s.attributes))
