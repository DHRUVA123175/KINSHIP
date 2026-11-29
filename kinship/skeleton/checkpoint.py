"""Open the asynchronous LangGraph checkpointer selected by the deployment environment.

Coding standard: .kiro/steering/coding-standards.md, section 1. The synchronous SQLite saver is
never imported. Development uses ``AsyncSqliteSaver``; production uses ``AsyncPostgresSaver``.
The caller owns the async context-manager lifetime and passes the opened saver to GraphConfig.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from kinship.config import Settings


@asynccontextmanager
async def open_checkpointer(settings: Settings) -> AsyncGenerator[object, None]:
    """Yield an async SQLite or Postgres saver according to ``KINSHIP_ENV``."""
    if settings.kinship_env == "prod":
        postgres_url = settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
        async with AsyncPostgresSaver.from_conn_string(postgres_url) as saver:
            yield saver
        return

    checkpoint_url = settings.checkpoint_url
    if checkpoint_url.startswith("sqlite:///"):
        checkpoint_path = checkpoint_url.removeprefix("sqlite:///")
    else:
        checkpoint_path = checkpoint_url
    Path(checkpoint_path).parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(checkpoint_path) as saver:
        yield saver


async def setup_checkpointer(settings: Settings) -> None:
    """Create the LangGraph checkpoint tables (idempotent). Run at deploy time, not at startup."""
    async with open_checkpointer(settings) as saver:
        if isinstance(saver, AsyncPostgresSaver | AsyncSqliteSaver):
            await saver.setup()


if __name__ == "__main__":
    import asyncio

    asyncio.run(setup_checkpointer(Settings()))
