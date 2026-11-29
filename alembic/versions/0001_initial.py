"""Initial schema: subjects, events, audit_log, reflections, teach_back_results.

Append-only enforcement for ``events`` and ``audit_log``:

* SQLite: BEFORE UPDATE / BEFORE DELETE triggers that abort.
* Postgres: a trigger function that raises, plus UPDATE, DELETE, TRUNCATE revoked from PUBLIC.
  Deployments should run the API under a role granted only SELECT and INSERT on these tables.

Postgres also gets the pgvector extension and the ``episodic_memories`` table (the dev
episodic store is chromadb, outside the database).

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-18
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APPEND_ONLY_TABLES = ("events", "audit_log")
EMBEDDING_DIMENSIONS = 384


def _json() -> sa.types.TypeEngine[Any]:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _ts(name: str, *, nullable: bool = False) -> sa.Column[Any]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "subjects",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("app_id", sa.String(64), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("locale", sa.String(35), nullable=False),
        _ts("created_at"),
        sa.Column("profile", _json(), nullable=False),
        sa.Column("baseline", _json(), nullable=False),
        sa.Column("current_plan", _json(), nullable=False),
        sa.Column("open_flags", _json(), nullable=False),
        _ts("last_reflected_at", nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("computed_through", sa.Uuid(), nullable=False),
        _ts("updated_at"),
    )
    op.create_index("ix_subjects_app_id", "subjects", ["app_id"])

    op.create_table(
        "events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "subject_id",
            sa.Uuid(),
            sa.ForeignKey("subjects.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        _ts("timestamp"),
        _ts("recorded_at"),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("payload", _json(), nullable=False),
        sa.Column("source", sa.String(220), nullable=False),
        sa.Column("audit", _json(), nullable=False),
        sa.Column("citations", _json(), nullable=False),
        sa.Column("causation_id", sa.Uuid(), nullable=True),
        sa.Column("correlation_id", sa.Uuid(), nullable=True),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False),
        sa.UniqueConstraint("subject_id", "seq", name="uq_events_subject_seq"),
    )
    op.create_index("ix_events_subject_timestamp", "events", ["subject_id", "timestamp"])
    op.create_index("ix_events_subject_type", "events", ["subject_id", "event_type"])
    op.create_index("ix_events_correlation_id", "events", ["correlation_id"])

    op.create_table(
        "audit_log",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column(
            "subject_id",
            sa.Uuid(),
            sa.ForeignKey("subjects.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("node", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("payload", _json(), nullable=False),
        _ts("created_at"),
    )
    op.create_index("ix_audit_log_run_id", "audit_log", ["run_id"])
    op.create_index("ix_audit_log_subject_id", "audit_log", ["subject_id"])

    op.create_table(
        "reflections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "subject_id",
            sa.Uuid(),
            sa.ForeignKey("subjects.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "event_id",
            sa.Uuid(),
            sa.ForeignKey("events.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        _ts("window_start"),
        _ts("window_end"),
        sa.Column("route", sa.String(16), nullable=False),
        sa.Column("report", _json(), nullable=False),
        _ts("created_at"),
    )
    op.create_index("ix_reflections_subject_id", "reflections", ["subject_id"])

    op.create_table(
        "teach_back_results",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "subject_id",
            sa.Uuid(),
            sa.ForeignKey("subjects.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "event_id",
            sa.Uuid(),
            sa.ForeignKey("events.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column("topic", sa.String(100), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("literacy_level", sa.Integer(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        _ts("created_at"),
    )
    op.create_index("ix_teach_back_results_subject_id", "teach_back_results", ["subject_id"])

    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        _sqlite_append_only()
    elif dialect == "postgresql":
        _postgres_append_only()
        _postgres_episodic()


def _sqlite_append_only() -> None:
    for table in APPEND_ONLY_TABLES:
        for action in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER {table}_no_{action.lower()} BEFORE {action} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
            )


def _postgres_append_only() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION kinship_reject_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME
                USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    for table in APPEND_ONLY_TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION kinship_reject_mutation()"
        )
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION kinship_reject_mutation()"
        )
        op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM PUBLIC")


def _postgres_episodic() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "episodic_memories",
        sa.Column("memory_id", sa.Uuid(), primary_key=True),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("source_event_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        _ts("occurred_at"),
        sa.Column("model_id", sa.String(200), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIMENSIONS), nullable=False),
    )
    op.create_index("ix_episodic_memories_subject_id", "episodic_memories", ["subject_id"])
    op.execute(
        "CREATE INDEX ix_episodic_memories_embedding ON episodic_memories "
        "USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.drop_table("episodic_memories")
    op.drop_table("teach_back_results")
    op.drop_table("reflections")
    op.drop_table("audit_log")
    op.drop_table("events")
    op.drop_table("subjects")
    if dialect == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS kinship_reject_mutation()")
