"""Persistence for API-owned tables: users, subject access, turns, contacts, revoked tokens.

Spec: .kiro/specs/api-backend/design.md, section 3. All methods are async and use the shared
``Database`` write/read sessions. The one-active-turn-per-subject rule is enforced by the
``uq_api_turns_active_subject`` unique constraint, so it holds across processes and backends.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, cast
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError

from kinship.api.models import (
    ApiUserRow,
    ChannelContactRow,
    RevokedTokenRow,
    SubjectAccessRow,
    TurnRow,
)
from kinship.log import get_logger
from kinship.skeleton.contracts import Subject
from kinship.skeleton.errors import KinshipError
from kinship.skeleton.memory.database import Database
from kinship.skeleton.memory.models import SubjectRow
from kinship.skeleton.types import Clock, RunId, SubjectId

log = get_logger(__name__)

TurnStatus = Literal["queued", "running", "paused", "completed", "failed"]
TurnOrigin = Literal["api", "webhook", "scheduler"]
ACTIVE_STATUSES: frozenset[str] = frozenset({"queued", "running", "paused"})
TERMINAL_STATUSES: frozenset[str] = frozenset({"completed", "failed"})


class TurnInProgressError(KinshipError):
    """The subject already has a queued, running, or paused turn."""


class ContactConflictError(KinshipError):
    """The channel address is already registered to another subject."""


@dataclass(frozen=True, slots=True)
class TurnRecord:
    turn_id: RunId
    subject_id: SubjectId
    app_id: str
    user_sub: str | None
    channel: str
    origin: TurnOrigin
    status: TurnStatus
    idempotency_key: str | None
    pending_decision_id: str | None
    error_code: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class SubjectSummary:
    subject: Subject
    version: int
    open_flag_count: int
    role: str


def _turn(row: TurnRow) -> TurnRecord:
    return TurnRecord(
        turn_id=RunId(row.id),
        subject_id=SubjectId(row.subject_id),
        app_id=row.app_id,
        user_sub=row.user_sub,
        channel=row.channel,
        origin=cast("TurnOrigin", row.origin),
        status=cast("TurnStatus", row.status),
        idempotency_key=row.idempotency_key,
        pending_decision_id=row.pending_decision_id,
        error_code=row.error_code,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _subject(row: SubjectRow) -> Subject:
    return Subject(
        subject_id=SubjectId(row.id),
        app_id=row.app_id,
        timezone=row.timezone,
        locale=row.locale,
        created_at=row.created_at,
        profile=row.profile,
    )


def _rowcount(result: object) -> int:
    """Rows matched by an UPDATE (SQLAlchemy returns a ``CursorResult`` for DML)."""
    return result.rowcount if isinstance(result, CursorResult) else 0


class ApiStore:
    """Async data access for the API tables."""

    def __init__(self, db: Database, clock: Clock) -> None:
        self._db = db
        self._clock = clock

    # ------------------------------------------------------------------ users and access
    async def upsert_user(self, sub: str, roles: Sequence[str]) -> None:
        now = self._clock.now()
        async with self._db.write() as session:
            row = await session.get(ApiUserRow, sub)
            if row is None:
                session.add(
                    ApiUserRow(sub=sub, roles=sorted(roles), first_seen_at=now, last_seen_at=now)
                )
            else:
                row.roles = sorted(roles)
                row.last_seen_at = now

    async def grant_access(self, subject_id: SubjectId, sub: str, role: str) -> None:
        async with self._db.write() as session:
            existing = await session.get(SubjectAccessRow, (subject_id, sub))
            if existing is None:
                session.add(
                    SubjectAccessRow(
                        subject_id=subject_id,
                        user_sub=sub,
                        role=role,
                        granted_at=self._clock.now(),
                    )
                )

    async def access_role(self, subject_id: SubjectId, sub: str) -> str | None:
        async with self._db.read() as session:
            row = await session.get(SubjectAccessRow, (subject_id, sub))
        return None if row is None else row.role

    async def list_subjects(
        self, sub: str, *, app_id: str | None, after: UUID | None, limit: int
    ) -> list[SubjectSummary]:
        stmt = (
            select(SubjectRow, SubjectAccessRow.role)
            .join(SubjectAccessRow, SubjectAccessRow.subject_id == SubjectRow.id)
            .where(SubjectAccessRow.user_sub == sub)
            .order_by(SubjectRow.id)
            .limit(limit)
        )
        if app_id is not None:
            stmt = stmt.where(SubjectRow.app_id == app_id)
        if after is not None:
            stmt = stmt.where(SubjectRow.id > after)
        async with self._db.read() as session:
            rows = (await session.execute(stmt)).all()
        return [
            SubjectSummary(
                subject=_subject(subject),
                version=subject.version,
                open_flag_count=len(subject.open_flags),
                role=role,
            )
            for subject, role in rows
        ]

    async def subject_ids_for_app(self, app_id: str) -> list[SubjectId]:
        """Subjects a scheduler hook targets. ``*`` selects every app."""
        stmt = select(SubjectRow.id).order_by(SubjectRow.id)
        if app_id != "*":
            stmt = stmt.where(SubjectRow.app_id == app_id)
        async with self._db.read() as session:
            ids = (await session.scalars(stmt)).all()
        return [SubjectId(value) for value in ids]

    # ------------------------------------------------------------------ turns
    async def create_turn(
        self,
        *,
        turn_id: RunId,
        subject_id: SubjectId,
        app_id: str,
        user_sub: str | None,
        channel: str,
        origin: TurnOrigin,
        idempotency_key: str | None,
    ) -> tuple[TurnRecord, bool]:
        """Insert a queued turn. Returns ``(turn, created)``; a repeated key returns the original.

        Raises ``TurnInProgressError`` when another turn for the subject is still active.
        """
        if idempotency_key is not None:
            existing = await self.turn_by_idempotency(subject_id, idempotency_key)
            if existing is not None:
                return existing, False
        now = self._clock.now()
        row = TurnRow(
            id=turn_id,
            subject_id=subject_id,
            app_id=app_id,
            user_sub=user_sub,
            channel=channel,
            origin=origin,
            status="queued",
            idempotency_key=idempotency_key,
            active_subject_id=subject_id,
            pending_decision_id=None,
            error_code=None,
            created_at=now,
            updated_at=now,
        )
        try:
            async with self._db.write() as session:
                session.add(row)
        except IntegrityError as exc:
            if idempotency_key is not None:
                existing = await self.turn_by_idempotency(subject_id, idempotency_key)
                if existing is not None:
                    return existing, False
            raise TurnInProgressError(str(subject_id)) from exc
        return _turn(row), True

    async def turn_by_idempotency(self, subject_id: SubjectId, key: str) -> TurnRecord | None:
        stmt = select(TurnRow).where(
            TurnRow.subject_id == subject_id, TurnRow.idempotency_key == key
        )
        async with self._db.read() as session:
            row = (await session.scalars(stmt)).first()
        return None if row is None else _turn(row)

    async def get_turn(self, turn_id: UUID) -> TurnRecord | None:
        async with self._db.read() as session:
            row = await session.get(TurnRow, turn_id)
        return None if row is None else _turn(row)

    async def list_turns(self, subject_id: SubjectId, *, limit: int) -> list[TurnRecord]:
        """A subject's turns, newest first."""
        stmt = (
            select(TurnRow)
            .where(TurnRow.subject_id == subject_id)
            .order_by(TurnRow.created_at.desc(), TurnRow.id.desc())
            .limit(limit)
        )
        async with self._db.read() as session:
            rows = (await session.scalars(stmt)).all()
        return [_turn(row) for row in rows]

    async def set_turn_status(
        self,
        turn_id: RunId,
        status: TurnStatus,
        *,
        pending_decision_id: str | None = None,
        error_code: str | None = None,
    ) -> None:
        """Move a turn to ``status``; terminal statuses release the subject's active slot."""
        values: dict[str, object] = {
            "status": status,
            "pending_decision_id": pending_decision_id,
            "error_code": error_code,
            "updated_at": self._clock.now(),
        }
        if status in TERMINAL_STATUSES:
            values["active_subject_id"] = None
        async with self._db.write() as session:
            await session.execute(update(TurnRow).where(TurnRow.id == turn_id).values(**values))

    async def claim_decision(self, turn_id: RunId, decision_id: str) -> bool:
        """Atomically take a pending HITL decision; only one caller can win it."""
        stmt = (
            update(TurnRow)
            .where(
                TurnRow.id == turn_id,
                TurnRow.status == "paused",
                TurnRow.pending_decision_id == decision_id,
            )
            .values(status="running", pending_decision_id=None, updated_at=self._clock.now())
        )
        async with self._db.write() as session:
            result = await session.execute(stmt)
        return _rowcount(result) == 1

    async def fail_interrupted_turns(self) -> int:
        """At startup, fail turns a previous process left queued or running.

        Paused turns are kept: their checkpoint survives a restart and can still be resumed.
        """
        stmt = (
            update(TurnRow)
            .where(TurnRow.status.in_(["queued", "running"]))
            .values(
                status="failed",
                error_code="interrupted_by_restart",
                active_subject_id=None,
                updated_at=self._clock.now(),
            )
        )
        async with self._db.write() as session:
            result = await session.execute(stmt)
        return _rowcount(result)

    # ------------------------------------------------------------------ contacts
    async def register_contact(
        self, *, subject_id: SubjectId, app_id: str, channel: str, digest: str
    ) -> None:
        async with self._db.write() as session:
            existing = await session.get(ChannelContactRow, (channel, digest))
            if existing is not None:
                if existing.subject_id != subject_id:
                    raise ContactConflictError(channel)
                return
            session.add(
                ChannelContactRow(
                    channel=channel,
                    contact_hash=digest,
                    subject_id=subject_id,
                    app_id=app_id,
                    created_at=self._clock.now(),
                )
            )

    async def resolve_contact(self, channel: str, digest: str) -> tuple[SubjectId, str] | None:
        async with self._db.read() as session:
            row = await session.get(ChannelContactRow, (channel, digest))
        return None if row is None else (SubjectId(row.subject_id), row.app_id)

    async def contact_channels(self, subject_id: SubjectId) -> list[str]:
        stmt = (
            select(ChannelContactRow.channel)
            .where(ChannelContactRow.subject_id == subject_id)
            .distinct()
            .order_by(ChannelContactRow.channel)
        )
        async with self._db.read() as session:
            return list((await session.scalars(stmt)).all())

    # ------------------------------------------------------------------ revocation
    async def revoke_token(self, jti: str, expires_at: datetime) -> None:
        async with self._db.write() as session:
            if await session.get(RevokedTokenRow, jti) is None:
                session.add(
                    RevokedTokenRow(jti=jti, expires_at=expires_at, revoked_at=self._clock.now())
                )

    async def is_revoked(self, jti: str) -> bool:
        async with self._db.read() as session:
            return await session.get(RevokedTokenRow, jti) is not None
