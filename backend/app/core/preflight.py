"""Readiness and preflight checks.

The same checks back the /api/health/ready endpoint (used by load balancers and orchestrators)
and `python -m app.core.preflight`, which a deployment runs before switching traffic over.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings, get_settings

BACKEND_DIR = Path(__file__).resolve().parents[2]


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    critical: bool = True

    def as_dict(self) -> dict:
        return asdict(self)


def migration_head() -> str | None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return ScriptDirectory.from_config(cfg).get_current_head()


async def check_database(engine: AsyncEngine) -> list[Check]:
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            current = (
                await conn.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar_one_or_none()
    except Exception as exc:  # any driver error means "not ready"
        return [Check("database", False, type(exc).__name__)]
    head = await asyncio.to_thread(migration_head)
    return [
        Check("database", True),
        Check(
            "migrations",
            current == head,
            "at head" if current == head else f"database at {current}, code expects {head}",
        ),
    ]


def _writable(path: Path) -> bool:
    path.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path, prefix=".probe-"):
        return True


async def check_media(settings: Settings) -> list[Check]:
    from app.media import ffmpeg

    checks: list[Check] = []
    try:
        ok = await asyncio.to_thread(_writable, Path(settings.media_root))
        checks.append(Check("media_storage", ok, "writable"))
    except OSError as exc:
        checks.append(Check("media_storage", False, type(exc).__name__))
    available = await asyncio.to_thread(ffmpeg.ffmpeg_available)
    # Only the video pipeline needs ffmpeg, so it does not take the API out of rotation.
    checks.append(
        Check(
            "ffmpeg",
            available,
            "found" if available else "not found; the video pipeline will fail",
            critical=False,
        )
    )
    return checks


def check_settings(settings: Settings) -> list[Check]:
    if settings.environment != "production":
        return [Check("settings", True, f"environment={settings.environment}", critical=False)]
    errors, warnings = settings.production_problems()
    checks = [Check("settings", not errors, "; ".join(errors) or "production settings look safe")]
    checks += [Check("settings_warning", False, w, critical=False) for w in warnings]
    return checks


def enforce_production_settings(settings: Settings) -> None:
    """Refuse to start in production with unsafe settings; log the softer warnings."""
    if settings.environment != "production":
        return
    from app.core.logging import get_logger

    log = get_logger("traceforge.settings")
    errors, warnings = settings.production_problems()
    for warning in warnings:
        log.warning("settings.production_warning", detail=warning)
    for error in errors:
        log.error("settings.production_error", detail=error)
    if errors:
        raise RuntimeError("Unsafe production settings: " + "; ".join(errors))


def summarize(checks: list[Check]) -> dict:
    ready = all(c.ok for c in checks if c.critical)
    return {"status": "ready" if ready else "not_ready", "checks": [c.as_dict() for c in checks]}


async def run_preflight(engine: AsyncEngine | None = None) -> dict:
    """All checks, including the production settings. Uses its own engine unless given one."""
    from app.core.db import dispose_engine, init_engine

    settings = get_settings()
    own = engine is None
    engine = engine or init_engine(settings.database_url)
    try:
        checks = check_settings(settings)
        checks += await check_database(engine)
        checks += await check_media(settings)
    finally:
        if own:
            await dispose_engine()
    return summarize(checks)


def format_report(result: dict) -> str:
    lines = []
    for c in result["checks"]:
        mark = "ok  " if c["ok"] else ("FAIL" if c["critical"] else "warn")
        lines.append(f"[{mark}] {c['name']}: {c['detail']}")
    lines.append(f"preflight: {result['status']}")
    return "\n".join(lines)


def main() -> int:
    result = asyncio.run(run_preflight())
    print(format_report(result))
    return 0 if result["status"] == "ready" else 1


if __name__ == "__main__":
    os.environ.setdefault("TRACEFORGE_LOG_LEVEL", "WARNING")
    sys.exit(main())
