"""API tables: api_users, subject_access, api_turns, channel_contacts, revoked_tokens.

These are mutable operational tables (access grants, turn status, logout revocations). They carry
no names, phone numbers, or clinical text: channel contacts are stored as keyed HMAC digests.

Revision ID: 0002_api
Revises: 0001_initial
Create Date: 2026-11-20
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_api"
down_revision: str | Sequence[str] | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _json() -> sa.types.TypeEngine[Any]:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _ts(name: str, *, nullable: bool = False) -> sa.Column[Any]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "api_users",
        sa.Column("sub", sa.String(128), primary_key=True),
        sa.Column("roles", _json(), nullable=False),
        _ts("first_seen_at"),
        _ts("last_seen_at"),
    )
    op.create_table(
        "subject_access",
        sa.Column(
            "subject_id",
            sa.Uuid(),
            sa.ForeignKey("subjects.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("user_sub", sa.String(128), primary_key=True),
        sa.Column("role", sa.String(32), nullable=False),
        _ts("granted_at"),
    )
    op.create_index("ix_subject_access_user_sub", "subject_access", ["user_sub"])
    op.create_table(
        "api_turns",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "subject_id",
            sa.Uuid(),
            sa.ForeignKey("subjects.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("app_id", sa.String(64), nullable=False),
        sa.Column("user_sub", sa.String(128), nullable=True),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("idempotency_key", sa.String(200), nullable=True),
        sa.Column("active_subject_id", sa.Uuid(), nullable=True),
        sa.Column("pending_decision_id", sa.String(64), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.UniqueConstraint("subject_id", "idempotency_key", name="uq_api_turns_idempotency"),
        sa.UniqueConstraint("active_subject_id", name="uq_api_turns_active_subject"),
    )
    op.create_index("ix_api_turns_subject_created", "api_turns", ["subject_id", "created_at"])
    op.create_table(
        "channel_contacts",
        sa.Column("channel", sa.String(16), primary_key=True),
        sa.Column("contact_hash", sa.String(64), primary_key=True),
        sa.Column(
            "subject_id",
            sa.Uuid(),
            sa.ForeignKey("subjects.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("app_id", sa.String(64), nullable=False),
        _ts("created_at"),
    )
    op.create_index("ix_channel_contacts_subject_id", "channel_contacts", ["subject_id"])
    op.create_table(
        "revoked_tokens",
        sa.Column("jti", sa.String(128), primary_key=True),
        _ts("expires_at"),
        _ts("revoked_at"),
    )


def downgrade() -> None:
    op.drop_table("revoked_tokens")
    op.drop_index("ix_channel_contacts_subject_id", table_name="channel_contacts")
    op.drop_table("channel_contacts")
    op.drop_index("ix_api_turns_subject_created", table_name="api_turns")
    op.drop_table("api_turns")
    op.drop_index("ix_subject_access_user_sub", table_name="subject_access")
    op.drop_table("subject_access")
    op.drop_table("api_users")
