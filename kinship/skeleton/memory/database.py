"""Async database access with separate write and read-only sessions.

Every write runs in one transaction (``Database.write``). Every read runs in a read-only
session (``Database.read``):

* SQLite: a second engine opens the same file with ``mode=ro``, so the driver rejects writes.
  Write transactions use ``BEGIN IMMEDIATE`` so concurrent appenders serialize instead of
  failing at commit.
* Postgres: the read engine sets ``postgresql_readonly``, so each read transaction is
  ``READ ONLY``.

In-memory SQLite is not supported: read and write engines must see the same file.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import URL, Connection, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from kinship.log import get_logger
from kinship.skeleton.errors import ConfigurationError

log = get_logger(__name__)

SQLITE_BUSY_TIMEOUT_SECONDS = 30


def _sqlite_read_only_url(url: URL) -> URL:
    database = url.database
    if not database or database == ":memory:":
        msg = "SQLite memory databases are not supported; use a file path"
        raise ConfigurationError(msg)
    path = Path(database).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    return url.set(database=f"file:{path}", query={"mode": "ro", "uri": "true"})


def _configure_sqlite_writer(engine: AsyncEngine) -> None:
    """Take the write lock at BEGIN and enforce foreign keys (SQLAlchemy pysqlite recipe)."""

    @event.listens_for(engine.sync_engine, "connect")
    def _on_connect(dbapi_connection: Any, _record: object) -> None:  # noqa: ANN401 - DBAPI object
        dbapi_connection.isolation_level = None  # let SQLAlchemy emit BEGIN itself
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    @event.listens_for(engine.sync_engine, "begin")
    def _on_begin(conn: Connection) -> None:
        conn.exec_driver_sql("BEGIN IMMEDIATE")


def _configure_sqlite_reader(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "connect")
    def _on_connect(dbapi_connection: Any, _record: object) -> None:  # noqa: ANN401 - DBAPI object
        dbapi_connection.isolation_level = None

    @event.listens_for(engine.sync_engine, "begin")
    def _on_begin(conn: Connection) -> None:
        conn.exec_driver_sql("BEGIN")


class Database:
    """Owns the write and read engines for one database URL."""

    def __init__(self, url: str, *, echo: bool = False) -> None:
        parsed = make_url(url)
        self.dialect: str = parsed.get_backend_name()
        if self.dialect == "sqlite":
            Path(parsed.database or "").resolve().parent.mkdir(parents=True, exist_ok=True)
            connect_args = {"timeout": SQLITE_BUSY_TIMEOUT_SECONDS}
            self._write_engine = create_async_engine(parsed, echo=echo, connect_args=connect_args)
            self._read_engine = create_async_engine(
                _sqlite_read_only_url(parsed), echo=echo, connect_args=connect_args
            )
            _configure_sqlite_writer(self._write_engine)
            _configure_sqlite_reader(self._read_engine)
        elif self.dialect == "postgresql":
            self._write_engine = create_async_engine(parsed, echo=echo, pool_pre_ping=True)
            self._read_engine = self._write_engine.execution_options(postgresql_readonly=True)
        else:
            msg = f"unsupported database dialect {self.dialect!r}"
            raise ConfigurationError(msg)
        self._writer = async_sessionmaker(self._write_engine, expire_on_commit=False)
        self._reader = async_sessionmaker(self._read_engine, expire_on_commit=False)
        log.info("database_opened", dialect=self.dialect)

    @asynccontextmanager
    async def write(self) -> AsyncGenerator[AsyncSession]:
        """One read-write transaction: committed on success, rolled back on any exception."""
        async with self._writer() as session, session.begin():
            yield session

    @asynccontextmanager
    async def read(self) -> AsyncGenerator[AsyncSession]:
        """One read-only transaction."""
        async with self._reader() as session, session.begin():
            yield session

    async def dispose(self) -> None:
        await self._write_engine.dispose()
        if self.dialect == "sqlite":  # Postgres read engine shares the write engine's pool
            await self._read_engine.dispose()
        log.info("database_closed", dialect=self.dialect)
