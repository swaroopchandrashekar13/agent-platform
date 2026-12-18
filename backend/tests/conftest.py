"""Test fixtures. Tests run against a real PostgreSQL database (TRACEFORGE_TEST_DATABASE_URL)."""

from __future__ import annotations

import os

TEST_DB = os.environ.get(
    "TRACEFORGE_TEST_DATABASE_URL",
    "postgresql+asyncpg://traceforge:traceforge@localhost:5432/traceforge_test",
)
os.environ["TRACEFORGE_DATABASE_URL"] = TEST_DB
os.environ["TRACEFORGE_ENVIRONMENT"] = "test"
os.environ["TRACEFORGE_JWT_SECRET"] = "test-secret-not-for-production-0123456789"
os.environ["TRACEFORGE_LOG_JSON"] = "false"
os.environ["TRACEFORGE_LOG_LEVEL"] = "WARNING"
import tempfile  # noqa: E402

from cryptography.fernet import Fernet  # noqa: E402

# Media files made by tests go to a throwaway folder.
os.environ["TRACEFORGE_MEDIA_ROOT"] = tempfile.mkdtemp(prefix="traceforge-media-")
# A fresh throwaway Fernet key for the secret vault, made for each test run.
os.environ["TRACEFORGE_SECRETS_KEY"] = Fernet.generate_key().decode()

import json  # noqa: E402
from pathlib import Path  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import text  # noqa: E402

from alembic import command  # noqa: E402
from app.agents.runtime import AgentRuntime  # noqa: E402
from app.core import db as db_module  # noqa: E402
from app.gateway.budget import BudgetGuard  # noqa: E402
from app.gateway.gateway import ModelGateway  # noqa: E402
from app.gateway.providers.anthropic_provider import AnthropicProvider  # noqa: E402
from app.gateway.providers.demo import DemoProvider  # noqa: E402
from app.gateway.providers.ollama import OllamaProvider  # noqa: E402
from app.gateway.registry import ModelCatalog  # noqa: E402
from app.main import app  # noqa: E402
from app.orchestrator.checkpoint import Checkpointer  # noqa: E402
from app.orchestrator.engine import WorkflowEngine  # noqa: E402
from app.orchestrator.worker import WorkflowWorker  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    """Apply the real Alembic migrations to the test database once per run."""
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DB)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(scope="session")
async def engine(migrated_db):
    engine = db_module.init_engine(TEST_DB)
    yield engine
    await db_module.dispose_engine()


@pytest.fixture(scope="session")
async def checkpoint_saver(engine):
    """LangGraph's PostgreSQL checkpointer on the test database (creates its tables)."""
    cp = Checkpointer(TEST_DB)
    saver = await cp.open()
    yield saver
    await cp.close()


@pytest.fixture(autouse=True)
async def clean_tables(engine, checkpoint_saver):
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE studio_ticks, studio_links, video_stats, media_assets, youtube_connections, video_projects, outbox_messages, research_contacts, job_applications, "
                "knowledge_documents, candidate_profiles, notifications, audit_logs, refresh_tokens, secrets, tool_calls, "
                "approval_requests, user_settings, system_controls, "
                "workflow_events, agent_messages, workflow_step_runs, workflow_runs, "
                "workflows, usage_records, executions, agents, budget_policies, users, "
                "checkpoints, checkpoint_blobs, checkpoint_writes CASCADE"
            )
        )
    yield


@pytest.fixture
def sessionmaker(engine):
    return db_module.get_sessionmaker()


# ---------- fake model backends ----------


class FakeOllama:
    """httpx MockTransport that behaves like a local Ollama server."""

    def __init__(self, reachable: bool = True, reply: str = "## Summary\nA real-looking brief."):
        self.reachable = reachable
        self.reply = reply
        self.requests: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if not self.reachable:
            raise httpx.ConnectError("connection refused", request=request)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
        body = json.loads(request.content)
        self.requests.append(body)
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "message": {"role": "assistant", "content": self.reply},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 120,
                "eval_count": 45,
            },
        )

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


class FakeAnthropicClient:
    def __init__(self, text="Paid answer", input_tokens=1000, output_tokens=500, stop="end_turn"):
        self.calls: list[dict] = []
        outer = self

        class _Messages:
            async def create(self, **kwargs):
                outer.calls.append(kwargs)
                return SimpleNamespace(
                    content=[SimpleNamespace(type="text", text=text)],
                    usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
                    stop_reason=stop,
                    model=kwargs["model"],
                )

        self.messages = _Messages()


def build_gateway(
    sessionmaker,
    *,
    ollama: FakeOllama | None = None,
    anthropic_client: FakeAnthropicClient | None = None,
    paid_global: bool = False,
    demo: bool = True,
) -> ModelGateway:
    ollama = ollama or FakeOllama()
    return ModelGateway(
        catalog=ModelCatalog.load(),
        providers={
            "demo": DemoProvider(enabled=demo),
            "ollama": OllamaProvider("http://ollama.test", transport=ollama.transport),
            "anthropic": AnthropicProvider(None, client=anthropic_client)
            if anthropic_client
            else AnthropicProvider(None),
        },
        guard=BudgetGuard(sessionmaker, paid_globally_enabled=paid_global),
        demo_enabled=demo,
    )


@pytest.fixture
def fake_ollama():
    return FakeOllama()


@pytest.fixture
async def client(sessionmaker, fake_ollama):
    gateway = build_gateway(sessionmaker, ollama=fake_ollama)
    app.state.gateway = gateway
    app.state.runtime = AgentRuntime(gateway)
    app.state.limiter.reset()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def register_and_login(client, email="owner@example.com", password="correct-horse-battery"):
    r = await client.post("/api/auth/register", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    r = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, r


@pytest.fixture
async def auth(client):
    headers, _ = await register_and_login(client)
    return headers


def build_worker(
    sessionmaker, gateway: ModelGateway, saver, *, worker_id: str = "test-worker", **kwargs
) -> WorkflowWorker:
    engine = WorkflowEngine(sessionmaker, AgentRuntime(gateway), saver, retry_backoff_seconds=0)
    return WorkflowWorker(sessionmaker, engine, worker_id=worker_id, **kwargs)
