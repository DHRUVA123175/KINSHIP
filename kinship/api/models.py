"""SQLAlchemy models for API-owned tables (migration ``0002_api``).

Spec: .kiro/specs/api-backend/design.md, section 3. These tables hold access control and turn
bookkeeping. They are mutable operational state, not part of the append-only event log: every
clinically meaningful fact still lands in ``events``. Contact addresses are never stored; only a
keyed HMAC of the normalized address is kept so inbound webhooks can be routed to a subject.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from kinship.skeleton.memory.models import Base


class ApiUserRow(Base):
    """An authenticated principal seen by the API. Holds no names or email addresses."""

    __tablename__ = "api_users"

    sub: Mapped[str] = mapped_column(String(128), primary_key=True)
    roles: Mapped[list[Any]]
    first_seen_at: Mapped[datetime]
    last_seen_at: Mapped[datetime]


class SubjectAccessRow(Base):
    """Grants one principal access to one subject."""

    __tablename__ = "subject_access"
    __table_args__ = (Index("ix_subject_access_user_sub", "user_sub"),)

    subject_id: Mapped[UUID] = mapped_column(
        ForeignKey("subjects.id", ondelete="RESTRICT"), primary_key=True
    )
    user_sub: Mapped[str] = mapped_column(String(128), primary_key=True)
    role: Mapped[str] = mapped_column(String(32))
    granted_at: Mapped[datetime]


class TurnRow(Base):
    """One graph run started through the API, a webhook, or the scheduler.

    ``active_subject_id`` equals ``subject_id`` while the turn is queued, running, or paused, and
    is NULL once it is terminal. Its unique constraint allows at most one active turn per subject
    on every backend, because the LangGraph thread is the subject.
    """

    __tablename__ = "api_turns"
    __table_args__ = (
        UniqueConstraint("subject_id", "idempotency_key", name="uq_api_turns_idempotency"),
        UniqueConstraint("active_subject_id", name="uq_api_turns_active_subject"),
        Index("ix_api_turns_subject_created", "subject_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    subject_id: Mapped[UUID] = mapped_column(ForeignKey("subjects.id", ondelete="RESTRICT"))
    app_id: Mapped[str] = mapped_column(String(64))
    user_sub: Mapped[str | None] = mapped_column(String(128))
    channel: Mapped[str] = mapped_column(String(16))
    origin: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    idempotency_key: Mapped[str | None] = mapped_column(String(200))
    active_subject_id: Mapped[UUID | None]
    pending_decision_id: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]


class ChannelContactRow(Base):
    """Routes an inbound channel address (as a keyed hash) to a subject."""

    __tablename__ = "channel_contacts"
    __table_args__ = (Index("ix_channel_contacts_subject_id", "subject_id"),)

    channel: Mapped[str] = mapped_column(String(16), primary_key=True)
    contact_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    subject_id: Mapped[UUID] = mapped_column(ForeignKey("subjects.id", ondelete="RESTRICT"))
    app_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime]


class RevokedTokenRow(Base):
    """A logged-out token id, kept until the token would have expired anyway."""

    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(String(128), primary_key=True)
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime]
