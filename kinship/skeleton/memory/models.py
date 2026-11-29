"""SQLAlchemy 2.0 ORM models for the persistent memory tiers.

Spec: .kiro/specs/memory-tiers/requirements.md. The schema is created only by Alembic
(``alembic/versions/0001_initial.py``); ``Base.metadata`` exists for autogenerate and for the
models-match-migrations test. Append-only enforcement (triggers, revoked grants) lives in the
migration because it is database DDL, not ORM state.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, override
from uuid import UUID

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Dialect,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

JsonColumn = JSON().with_variant(JSONB(), "postgresql")


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC datetimes on every backend.

    Postgres stores TIMESTAMPTZ. SQLite has no timezone type, so values are stored as naive UTC
    and re-attached to UTC on load. Naive inputs are rejected rather than guessed.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    @override
    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            msg = "naive datetime passed to a UTC column"
            raise ValueError(msg)
        utc = value.astimezone(UTC)
        return utc.replace(tzinfo=None) if dialect.name == "sqlite" else utc

    @override
    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class Base(DeclarativeBase):
    type_annotation_map: dict[Any, Any] = {  # noqa: RUF012 - SQLAlchemy reads this class attribute
        datetime: UTCDateTime(),
        UUID: Uuid(as_uuid=True),
        dict[str, Any]: JsonColumn,
        list[Any]: JsonColumn,
    }


class SubjectRow(Base):
    """Derived state per subject (the ``subjects`` table). Recomputable from the event log."""

    __tablename__ = "subjects"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    app_id: Mapped[str] = mapped_column(String(64), index=True)
    timezone: Mapped[str] = mapped_column(String(64))
    locale: Mapped[str] = mapped_column(String(35))
    created_at: Mapped[datetime]
    profile: Mapped[dict[str, Any]]
    baseline: Mapped[dict[str, Any]]
    current_plan: Mapped[dict[str, Any]]
    open_flags: Mapped[list[Any]]
    last_reflected_at: Mapped[datetime | None]
    version: Mapped[int] = mapped_column(Integer)
    computed_through: Mapped[UUID]
    updated_at: Mapped[datetime]


class EventRow(Base):
    """The append-only event log (the ``events`` table)."""

    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("subject_id", "seq", name="uq_events_subject_seq"),
        Index("ix_events_subject_timestamp", "subject_id", "timestamp"),
        Index("ix_events_subject_type", "subject_id", "event_type"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    subject_id: Mapped[UUID] = mapped_column(ForeignKey("subjects.id", ondelete="RESTRICT"))
    seq: Mapped[int] = mapped_column(Integer)
    timestamp: Mapped[datetime]
    recorded_at: Mapped[datetime]
    event_type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]]
    source: Mapped[str] = mapped_column(String(220))
    audit: Mapped[dict[str, Any]]
    citations: Mapped[list[Any]]
    causation_id: Mapped[UUID | None]
    correlation_id: Mapped[UUID | None] = mapped_column(index=True)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class AuditLogRow(Base):
    """Append-only operational audit records (node runs, HITL decisions, deliveries)."""

    __tablename__ = "audit_log"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    run_id: Mapped[UUID | None] = mapped_column(index=True)
    subject_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("subjects.id", ondelete="RESTRICT"), index=True
    )
    node: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]]
    created_at: Mapped[datetime]


class ReflectionRow(Base):
    """Derived index of ``reflection_recorded`` events (populated in Phase 4)."""

    __tablename__ = "reflections"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    subject_id: Mapped[UUID] = mapped_column(
        ForeignKey("subjects.id", ondelete="RESTRICT"), index=True
    )
    event_id: Mapped[UUID] = mapped_column(
        ForeignKey("events.id", ondelete="RESTRICT"), unique=True
    )
    window_start: Mapped[datetime]
    window_end: Mapped[datetime]
    route: Mapped[str] = mapped_column(String(16))
    report: Mapped[dict[str, Any]]
    created_at: Mapped[datetime]


class TeachBackResultRow(Base):
    """Derived index of ``teach_back_scored`` events (populated with App B)."""

    __tablename__ = "teach_back_results"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    subject_id: Mapped[UUID] = mapped_column(
        ForeignKey("subjects.id", ondelete="RESTRICT"), index=True
    )
    event_id: Mapped[UUID] = mapped_column(
        ForeignKey("events.id", ondelete="RESTRICT"), unique=True
    )
    topic: Mapped[str] = mapped_column(String(100))
    attempt: Mapped[int] = mapped_column(Integer)
    literacy_level: Mapped[int] = mapped_column(Integer)
    score: Mapped[float] = mapped_column(Float)
    passed: Mapped[bool] = mapped_column(Boolean)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime]
