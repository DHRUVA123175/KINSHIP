"""Migrations 0001 and 0002 create exactly what the ORM models describe, and downgrades cleanly."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, inspect

from kinship.api import models as api_models
from kinship.skeleton.memory.models import Base
from tests.support import run_alembic

TABLES = {
    "subjects",
    "events",
    "audit_log",
    "reflections",
    "teach_back_results",
    "api_users",
    "subject_access",
    "api_turns",
    "channel_contacts",
    "revoked_tokens",
}


def _sync_url(path: Path) -> str:
    return f"sqlite:///{path}"  # inspection only; the application never uses a sync engine


def test_upgrade_creates_tables_matching_models_and_downgrade_removes_them(
    tmp_path: Path,
) -> None:
    assert api_models.Base is Base  # API tables share the memory metadata
    db = tmp_path / "m.sqlite"
    run_alembic(f"sqlite+aiosqlite:///{db}", "head")
    engine = create_engine(_sync_url(db))
    try:
        insp = inspect(engine)
        assert set(insp.get_table_names()) - {"alembic_version"} == TABLES
        for table in Base.metadata.sorted_tables:
            migrated = {c["name"] for c in insp.get_columns(table.name)}
            assert migrated == set(table.columns.keys()), table.name
        with engine.connect() as conn:
            triggers = {
                row[0]
                for row in conn.exec_driver_sql(
                    "SELECT name FROM sqlite_master WHERE type = 'trigger'"
                )
            }
        assert triggers == {
            "events_no_update",
            "events_no_delete",
            "audit_log_no_update",
            "audit_log_no_delete",
        }
    finally:
        engine.dispose()

    run_alembic(f"sqlite+aiosqlite:///{db}", "base", downgrade=True)
    engine = create_engine(_sync_url(db))
    try:
        assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    finally:
        engine.dispose()
