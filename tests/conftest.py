"""Fixtures for memory-backed tests.

Databases are fresh per test and created by the real Alembic migration, so append-only triggers
are present. SQLite always runs. Postgres runs too when ``KINSHIP_TEST_POSTGRES_URL`` points at
a disposable database with the pgvector extension available (it is migrated down and up).
"""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest

from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.memory.database import Database
from kinship.skeleton.memory.derived_state import DerivedStateStore
from kinship.skeleton.memory.episodic import ChromaVectorStore, EpisodicStore
from kinship.skeleton.memory.event_log import EventLog
from kinship.skeleton.testing import FixedClock
from tests.support import HashingEmbedder, run_alembic

POSTGRES_URL = os.environ.get("KINSHIP_TEST_POSTGRES_URL")


@pytest.fixture(params=["sqlite", *(["postgres"] if POSTGRES_URL else [])])
def db_url(request: pytest.FixtureRequest, tmp_path: Path) -> str:
    if request.param == "postgres" and POSTGRES_URL:
        run_alembic(POSTGRES_URL, "base", downgrade=True)
        url = POSTGRES_URL
    else:
        url = f"sqlite+aiosqlite:///{tmp_path / 'kinship.sqlite'}"
    run_alembic(url, "head")
    return url


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock()


@pytest.fixture
def embedder() -> HashingEmbedder:
    return HashingEmbedder()


@pytest.fixture
async def database(db_url: str) -> AsyncGenerator[Database]:
    db = Database(db_url)
    yield db
    await db.dispose()


@pytest.fixture
def event_log(database: Database, clock: FixedClock) -> EventLog:
    return EventLog(database, clock)


@pytest.fixture
def derived(database: Database, event_log: EventLog, clock: FixedClock) -> DerivedStateStore:
    return DerivedStateStore(database, event_log, clock)


@pytest.fixture
def memory(
    database: Database,
    event_log: EventLog,
    derived: DerivedStateStore,
    embedder: HashingEmbedder,
    tmp_path: Path,
) -> KinshipMemory:
    vectors = ChromaVectorStore(tmp_path / "chroma", "test_episodic")
    return KinshipMemory(
        db=database,
        events=event_log,
        derived=derived,
        episodic=EpisodicStore(embedder, vectors),
    )
