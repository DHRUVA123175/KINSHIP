"""Append-only, hash-chained event log: the source of truth for every subject.

Spec: .kiro/specs/memory-tiers/requirements.md, section 2. Append-only is enforced three times:

1. This class has no update or delete path.
2. Database triggers reject UPDATE and DELETE on ``events`` (migration 0001).
3. On Postgres, UPDATE, DELETE, and TRUNCATE are revoked from PUBLIC.

Each event gets a gapless per-subject ``seq`` and ``hash = sha256(canonical event JSON)``, where
the canonical JSON includes ``prev_hash``. Any edit to a stored row breaks the chain
(``verify_chain``). Appends for one subject serialize on the subject row lock (Postgres
``SELECT ... FOR UPDATE``; SQLite ``BEGIN IMMEDIATE``).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import select

from kinship.log import get_logger, operation
from kinship.skeleton.contracts import CitationSource, Event, StoredEvent
from kinship.skeleton.errors import (
    CitationUnresolvedError,
    CrossSubjectReferenceError,
    SubjectNotFoundError,
)
from kinship.skeleton.memory.models import EventRow, SubjectRow
from kinship.skeleton.types import Clock, EventId, RunId, SubjectId

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from kinship.skeleton.memory.database import Database

log = get_logger(__name__)

GENESIS_HASH = "0" * 64
MAX_PAGE = 5000


def event_hash(event: StoredEvent) -> str:
    """SHA-256 over the canonical JSON of the stored event, excluding ``hash`` itself."""
    body = event.model_dump(mode="json", exclude={"hash"})
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ChainVerification:
    """Result of checking one subject's hash chain."""

    ok: bool
    checked: int
    first_bad_seq: int | None = None
    reason: str | None = None


def verify_chain(events: Sequence[StoredEvent]) -> ChainVerification:
    """Check seq continuity, prev-hash links, and every hash. Pure; works on any event list."""
    prev = GENESIS_HASH
    for expected_seq, ev in enumerate(events, start=1):
        if ev.seq != expected_seq:
            return ChainVerification(False, expected_seq - 1, ev.seq, "seq gap")
        if ev.prev_hash != prev:
            return ChainVerification(False, expected_seq - 1, ev.seq, "broken prev_hash link")
        if event_hash(ev) != ev.hash:
            return ChainVerification(False, expected_seq - 1, ev.seq, "hash mismatch")
        prev = ev.hash
    return ChainVerification(True, len(events))


def _row_to_event(row: EventRow) -> StoredEvent:
    return StoredEvent.model_validate(
        {
            "event_id": row.id,
            "subject_id": row.subject_id,
            "event_type": row.event_type,
            "timestamp": row.timestamp,
            "payload": row.payload,
            "source": _parse_source(row.source),
            "audit": row.audit,
            "citations": row.citations,
            "causation_id": row.causation_id,
            "correlation_id": row.correlation_id,
            "seq": row.seq,
            "recorded_at": row.recorded_at,
            "prev_hash": row.prev_hash,
            "hash": row.hash,
        }
    )


def _parse_source(text: str) -> dict[str, str]:
    kind, _, name = text.partition(":")
    return {"kind": kind, "name": name}


class EventLog:
    """Async repository over the ``events`` table. Append and read only."""

    def __init__(self, db: Database, clock: Clock) -> None:
        self._db = db
        self._clock = clock

    # ------------------------------------------------------------------ writes
    async def append_event(self, event: Event) -> EventId:
        """Append one event in its own transaction and return its id."""
        async with self._db.write() as session:
            stored = await self.append_within(session, event)
        return stored.event_id

    async def append_within(self, session: AsyncSession, event: Event) -> StoredEvent:
        """Append inside the caller's write transaction (used to journal derived state).

        Raises SubjectNotFoundError, CrossSubjectReferenceError, CitationUnresolvedError.
        """
        with operation(
            log,
            "event_log.append",
            subject_id=str(event.subject_id),
            event_type=event.event_type,
            event_id=str(event.event_id),
        ) as result:
            locked = await session.execute(
                select(SubjectRow.id).where(SubjectRow.id == event.subject_id).with_for_update()
            )
            if locked.scalar_one_or_none() is None:
                raise SubjectNotFoundError(str(event.subject_id))
            await self._check_references(session, event)

            last = (
                await session.execute(
                    select(EventRow.seq, EventRow.hash)
                    .where(EventRow.subject_id == event.subject_id)
                    .order_by(EventRow.seq.desc())
                    .limit(1)
                )
            ).first()
            seq, prev_hash = (1, GENESIS_HASH) if last is None else (last[0] + 1, last[1])
            draft = StoredEvent.model_validate(
                {
                    **event.model_dump(),
                    "seq": seq,
                    "recorded_at": self._clock.now(),
                    "prev_hash": prev_hash,
                    "hash": GENESIS_HASH,
                }
            )
            stored = draft.model_copy(update={"hash": event_hash(draft)})
            session.add(
                EventRow(
                    id=stored.event_id,
                    subject_id=stored.subject_id,
                    seq=stored.seq,
                    timestamp=stored.timestamp,
                    recorded_at=stored.recorded_at,
                    event_type=stored.event_type,
                    payload=stored.model_dump(mode="json")["payload"],
                    source=str(stored.source),
                    audit=stored.audit.model_dump(mode="json"),
                    citations=[c.model_dump(mode="json") for c in stored.citations],
                    causation_id=stored.causation_id,
                    correlation_id=stored.correlation_id,
                    prev_hash=stored.prev_hash,
                    hash=stored.hash,
                )
            )
            await session.flush()
            result["seq"] = seq
            return stored

    async def _check_references(self, session: AsyncSession, event: Event) -> None:
        """Every referenced event must exist and belong to the same subject."""
        refs = {EventId(c.ref_uuid()) for c in event.citations if c.source is CitationSource.EVENT}
        if event.causation_id is not None:
            refs.add(event.causation_id)
        if not refs:
            return
        rows = await session.execute(
            select(EventRow.id, EventRow.subject_id).where(EventRow.id.in_(refs))
        )
        owners = {row[0]: row[1] for row in rows}
        missing = refs - owners.keys()
        if missing:
            raise CitationUnresolvedError(f"unknown events: {sorted(map(str, missing))}")
        if any(owner != event.subject_id for owner in owners.values()):
            raise CrossSubjectReferenceError(
                f"event {event.event_id} references another subject's events"
            )

    # ------------------------------------------------------------------ reads
    async def get_event(self, event_id: EventId) -> StoredEvent | None:
        with operation(log, "event_log.get_event", event_id=str(event_id)) as result:
            async with self._db.read() as session:
                row = await session.get(EventRow, event_id)
            result["found"] = row is not None
            return None if row is None else _row_to_event(row)

    async def get_events(
        self,
        subject_id: SubjectId,
        since: datetime | None = None,
        *,
        event_types: Sequence[str] | None = None,
        after_seq: int = 0,
        limit: int = 500,
    ) -> list[StoredEvent]:
        """Events in ``seq`` order. ``since`` filters on world time (``timestamp >= since``)."""
        limit = max(1, min(limit, MAX_PAGE))
        with operation(log, "event_log.get_events", subject_id=str(subject_id)) as result:
            stmt = (
                select(EventRow)
                .where(EventRow.subject_id == subject_id, EventRow.seq > after_seq)
                .order_by(EventRow.seq)
                .limit(limit)
            )
            if since is not None:
                stmt = stmt.where(EventRow.timestamp >= since)
            if event_types is not None:
                stmt = stmt.where(EventRow.event_type.in_(list(event_types)))
            async with self._db.read() as session:
                rows = (await session.scalars(stmt)).all()
            result["count"] = len(rows)
            return [_row_to_event(r) for r in rows]

    async def get_events_by_type(
        self,
        subject_id: SubjectId,
        event_type: str,
        *,
        since: datetime | None = None,
        limit: int = 500,
    ) -> list[StoredEvent]:
        return await self.get_events(subject_id, since, event_types=[event_type], limit=limit)

    async def get_events_by_correlation(
        self,
        subject_id: SubjectId,
        correlation_id: RunId,
        *,
        event_types: Sequence[str] | None = None,
        limit: int = MAX_PAGE,
    ) -> list[StoredEvent]:
        """One subject's events written by one run (``correlation_id``), in ``seq`` order."""
        limit = max(1, min(limit, MAX_PAGE))
        with operation(
            log, "event_log.get_events_by_correlation", subject_id=str(subject_id)
        ) as result:
            stmt = (
                select(EventRow)
                .where(EventRow.subject_id == subject_id, EventRow.correlation_id == correlation_id)
                .order_by(EventRow.seq)
                .limit(limit)
            )
            if event_types is not None:
                stmt = stmt.where(EventRow.event_type.in_(list(event_types)))
            async with self._db.read() as session:
                rows = (await session.scalars(stmt)).all()
            result["count"] = len(rows)
            return [_row_to_event(r) for r in rows]

    async def get_recent(self, subject_id: SubjectId, n: int) -> list[StoredEvent]:
        """The last ``n`` events in ascending ``seq`` order."""
        n = max(1, min(n, MAX_PAGE))
        with operation(log, "event_log.get_recent", subject_id=str(subject_id), n=n) as result:
            stmt = (
                select(EventRow)
                .where(EventRow.subject_id == subject_id)
                .order_by(EventRow.seq.desc())
                .limit(n)
            )
            async with self._db.read() as session:
                rows = (await session.scalars(stmt)).all()
            result["count"] = len(rows)
            return [_row_to_event(r) for r in reversed(rows)]

    async def get_event_timeline(
        self, subject_id: SubjectId, start: datetime, end: datetime
    ) -> list[StoredEvent]:
        """Events whose world ``timestamp`` falls in ``[start, end)``, in world-time order.

        Differs from ``get_events`` when facts are reported late (a symptom from Tuesday logged
        on Friday): the reflector reasons over world time, not arrival order.
        """
        with operation(log, "event_log.get_event_timeline", subject_id=str(subject_id)) as result:
            stmt = (
                select(EventRow)
                .where(
                    EventRow.subject_id == subject_id,
                    EventRow.timestamp >= start,
                    EventRow.timestamp < end,
                )
                .order_by(EventRow.timestamp, EventRow.seq)
                .limit(MAX_PAGE)
            )
            async with self._db.read() as session:
                rows = (await session.scalars(stmt)).all()
            result["count"] = len(rows)
            return [_row_to_event(r) for r in rows]

    async def get_all_events(
        self, subject_id: SubjectId, *, event_types: Sequence[str] | None = None
    ) -> list[StoredEvent]:
        """Every matching event for a subject in ``seq`` order, fetched page by page."""
        events: list[StoredEvent] = []
        after = 0
        while True:
            page = await self.get_events(
                subject_id, event_types=event_types, after_seq=after, limit=MAX_PAGE
            )
            events.extend(page)
            if len(page) < MAX_PAGE:
                return events
            after = page[-1].seq

    async def verify_subject_chain(self, subject_id: SubjectId) -> ChainVerification:
        """Verify the full hash chain for one subject."""
        verification = verify_chain(await self.get_all_events(subject_id))
        if not verification.ok:
            log.error(
                "event_chain_broken",
                subject_id=str(subject_id),
                first_bad_seq=verification.first_bad_seq,
                reason=verification.reason,
            )
        return verification
