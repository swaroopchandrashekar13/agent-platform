"""OpenTelemetry tracing and metrics.

The code always talks to the OpenTelemetry API, which does nothing until a provider is set up,
so tracing costs almost nothing when it is off. `setup_telemetry` turns it on when
TRACEFORGE_OTEL_ENABLED=true: spans and metrics are then exported over OTLP/HTTP to the endpoint
in the standard OTEL_EXPORTER_OTLP_ENDPOINT variable (for example an OpenTelemetry Collector).

What is recorded: ids, model and tool names, statuses, token counts, cost and durations.
What is never recorded: prompts, model output, tool arguments or results, secrets, email
addresses. HTTP spans carry the route template, not the query string.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from opentelemetry import metrics, trace
from opentelemetry.trace import Span, Status, StatusCode

from app.core.logging import get_logger

log = get_logger(__name__)

SERVICE_NAME = "traceforge"
tracer = trace.get_tracer("traceforge")
meter = metrics.get_meter("traceforge")

# ---- metrics (names follow OpenTelemetry conventions: dotted, unit in the instrument) ----
model_calls = meter.create_counter(
    "traceforge.model.calls", unit="{call}", description="Model attempts by outcome"
)
model_tokens = meter.create_counter(
    "traceforge.model.tokens", unit="{token}", description="Tokens used, by direction"
)
model_cost = meter.create_counter(
    "traceforge.model.cost", unit="USD", description="Model spend recorded by the budget guard"
)
model_latency = meter.create_histogram(
    "traceforge.model.duration", unit="ms", description="Successful model call latency"
)
workflow_runs = meter.create_counter(
    "traceforge.workflow.runs", unit="{run}", description="Workflow executions by final status"
)
workflow_steps = meter.create_counter(
    "traceforge.workflow.steps", unit="{step}", description="Workflow steps by status"
)
step_duration = meter.create_histogram(
    "traceforge.workflow.step.duration", unit="ms", description="Time spent running a step"
)
tool_calls = meter.create_counter(
    "traceforge.tool.calls", unit="{call}", description="Tool calls by outcome"
)

# Attribute keys that must never be attached to telemetry.
FORBIDDEN_KEYS = frozenset(
    {"prompt", "system", "messages", "output", "text", "args", "result", "email", "secret"}
)


def _clean(attributes: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in attributes.items():
        if value is None or key.split(".")[-1] in FORBIDDEN_KEYS:
            continue
        out[key] = value if isinstance(value, bool | int | float) else str(value)
    return out


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[Span]:
    """Start a span; exceptions mark it as an error and are re-raised."""
    with tracer.start_as_current_span(
        name, attributes=_clean(attributes), record_exception=True, set_status_on_exception=True
    ) as current:
        yield current


def set_attributes(current: Span, **attributes: Any) -> None:
    current.set_attributes(_clean(attributes))


def mark_error(current: Span, description: str) -> None:
    current.set_status(Status(StatusCode.ERROR, description[:200]))


def record(counter, amount: float = 1, **attributes: Any) -> None:
    counter.add(amount, _clean(attributes))


_configured = False


def setup_telemetry(settings, app=None, engine=None) -> bool:
    """Install the OpenTelemetry SDK and instrumentation. Returns True when telemetry is on."""
    global _configured
    if not settings.otel_enabled:
        return False
    try:
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.sdk.trace.sampling import ParentBasedTraceIdRatio
    except ImportError:
        log.warning(
            "telemetry.sdk_missing",
            hint='install the extra: pip install "traceforge-backend[otel]"',
        )
        return False

    if not _configured:
        resource = Resource.create(
            {
                "service.name": settings.otel_service_name,
                "deployment.environment.name": settings.environment,
            }
        )
        provider = TracerProvider(
            resource=resource, sampler=ParentBasedTraceIdRatio(settings.otel_sample_ratio)
        )
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        trace.set_tracer_provider(provider)
        reader = PeriodicExportingMetricReader(OTLPMetricExporter())
        metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))
        _configured = True

    instrument(app=app, engine=engine)
    log.info("telemetry.enabled", sample_ratio=settings.otel_sample_ratio)
    return True


def instrument(app=None, engine=None) -> None:
    """Add automatic spans for HTTP requests, SQL queries and outgoing HTTP calls."""
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
    except ImportError:
        log.warning("telemetry.instrumentation_missing")
        return
    if app is not None and not getattr(app.state, "otel_instrumented", False):
        # Health checks are polled constantly and would drown out real traffic.
        FastAPIInstrumentor.instrument_app(
            app, excluded_urls="/api/health.*", server_request_hook=server_request_hook
        )
        app.state.otel_instrumented = True
    if engine is not None:
        SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine)
    httpx_instrumentor = HTTPXClientInstrumentor()
    if not httpx_instrumentor.is_instrumented_by_opentelemetry:
        httpx_instrumentor.instrument(
            request_hook=client_request_hook, async_request_hook=async_client_request_hook
        )


# Query strings carry secrets here: signed media links (?token=), the OAuth callback's code and
# state, and API keys some services take as ?key=. Spans keep the path only.
URL_ATTRIBUTES = ("url.full", "http.url")
QUERY_ATTRIBUTES = ("url.query",)
TARGET_ATTRIBUTES = ("http.target",)


def strip_url(url: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


def _scrub(current: Span, full_url: str | None = None) -> None:
    if not current.is_recording():
        return
    attributes = getattr(current, "attributes", None) or {}
    for key in URL_ATTRIBUTES:
        value = attributes.get(key) or (full_url if key == "url.full" else None)
        if value:
            current.set_attribute(key, strip_url(str(value)))
    for key in QUERY_ATTRIBUTES:
        if attributes.get(key):
            current.set_attribute(key, "[redacted]")
    for key in TARGET_ATTRIBUTES:
        if attributes.get(key):
            current.set_attribute(key, str(attributes[key]).split("?", 1)[0])


def server_request_hook(current: Span, scope: dict) -> None:
    _scrub(current)


def client_request_hook(current: Span, request) -> None:
    _scrub(current, str(request.url))


async def async_client_request_hook(current: Span, request) -> None:
    _scrub(current, str(request.url))
