"""LangGraph checkpoint storage in the platform's own PostgreSQL database.

The official `AsyncPostgresSaver` keeps graph state after every superstep, so a workflow
interrupted by a crash or restart continues from its last checkpoint. Its tables
(`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`) are created
by `setup()` and are deliberately left out of the Alembic metadata (see alembic/env.py).
"""

from __future__ import annotations

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

LANGGRAPH_TABLES = frozenset(
    {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"}
)


def psycopg_conninfo(sqlalchemy_url: str) -> str:
    """postgresql+asyncpg://... -> postgresql://... (psycopg's format)."""
    scheme, _, rest = sqlalchemy_url.partition("://")
    return f"postgresql://{rest}" if scheme.startswith("postgresql") else sqlalchemy_url


class Checkpointer:
    """Owns the connection pool and the saver."""

    def __init__(self, database_url: str, *, max_size: int = 5) -> None:
        self.pool = AsyncConnectionPool(
            psycopg_conninfo(database_url),
            max_size=max_size,
            open=False,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        )
        self.saver = AsyncPostgresSaver(self.pool)  # type: ignore[arg-type]

    async def open(self) -> AsyncPostgresSaver:
        await self.pool.open()
        await self.saver.setup()
        return self.saver

    async def close(self) -> None:
        await self.pool.close()
