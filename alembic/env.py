"""Alembic migration environment, configured for async SQLAlchemy.

Online migrations run through an ``AsyncEngine`` (``aiosqlite`` in dev, async ``psycopg`` in
prod) using ``connection.run_sync``. Offline mode renders SQL without connecting.

``DATABASE_URL`` comes from the environment, falling back to ``.env`` and then to the dev SQLite
file. ``TARGET_METADATA`` is ``None`` until the Phase 1 ORM models exist; Phase 1 replaces it with
``kinship.skeleton.memory.models.Base.metadata`` so ``alembic revision --autogenerate`` works.
Schema reference: .kiro/specs/memory-tiers.md.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import TYPE_CHECKING

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

if TYPE_CHECKING:
    from sqlalchemy import MetaData
    from sqlalchemy.engine import Connection

DEFAULT_DATABASE_URL = "sqlite+aiosqlite:///./var/kinship.sqlite"
ASYNC_DRIVERS = ("sqlite+aiosqlite", "postgresql+psycopg", "postgresql+asyncpg")

TARGET_METADATA: MetaData | None = None


def _read_dotenv_value(key: str, dotenv: Path) -> str | None:
    """Return ``key`` from a simple KEY=VALUE .env file, or None. No interpolation."""
    if not dotenv.is_file():
        return None
    for raw in dotenv.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        if name.strip() == key:
            return value.strip().strip("'\"")
    return None


def database_url() -> str:
    """Resolve the async database URL and reject sync drivers."""
    url = (
        os.environ.get("DATABASE_URL")
        or _read_dotenv_value("DATABASE_URL", Path(".env"))
        or DEFAULT_DATABASE_URL
    )
    if not url.startswith(ASYNC_DRIVERS):
        msg = f"DATABASE_URL must use an async driver ({', '.join(ASYNC_DRIVERS)})"
        raise RuntimeError(msg)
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
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
