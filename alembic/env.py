"""Alembic migration environment, configured for async SQLAlchemy.

Online migrations run through an ``AsyncEngine`` (``aiosqlite`` in dev, async ``psycopg`` in
prod) using ``connection.run_sync``. Offline mode renders SQL without connecting.

The URL comes from ``config.attributes["database_url"]`` when a caller (tests, tooling) sets it,
otherwise from ``kinship.config.Settings`` (``DATABASE_URL`` env var, then ``.env``), which also
rejects sync drivers. Schema reference: .kiro/specs/memory-tiers/requirements.md.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_engine_from_config

from kinship.config import Settings
from kinship.skeleton.memory.models import Base

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection

TARGET_METADATA = Base.metadata


def database_url() -> str:
    override = context.config.attributes.get("database_url")
    url = override if isinstance(override, str) else Settings().database_url
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite" and parsed.database:
        Path(parsed.database).resolve().parent.mkdir(parents=True, exist_ok=True)
    return url


def run_migrations_offline() -> None:
    """Render migration SQL to stdout without a database connection."""
    context.configure(
        url=database_url(),
        target_metadata=TARGET_METADATA,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _run_sync_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=TARGET_METADATA,
        render_as_batch=connection.dialect.name == "sqlite",  # SQLite needs batch ALTER
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    """Run migrations through an async engine."""
    section = context.config.get_section(context.config.config_ini_section) or {}
    section["sqlalchemy.url"] = database_url()
    engine = async_engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(_run_sync_migrations)
            await connection.commit()
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
