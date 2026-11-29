"""``KinshipMemory``: the MemoryBackend implementation composing the three persistent tiers.

Spec: .kiro/specs/memory-tiers/requirements.md.
This is the only object the graph talks to for memory. It
adds the cross-tier rules no single store can enforce on its own:

* Callers cannot append journal event types; derived state changes go through
  ``update_derived_state`` so they are always journaled.
* An episodic memory must point at an existing event of the same subject and event type.
* ``load_subject`` assembles a SubjectState that mixes no other subject's data.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from kinship.log import get_logger, operation
from kinship.skeleton.contracts import (
    AuditTrail,
    DerivedState,
    EpisodicMemory,
    Event,
    EventSource,
    StateMutation,
    StoredEvent,
    Subject,
    SubjectState,
)
from kinship.skeleton.errors import (
    CrossSubjectReferenceError,
    EpisodicSourceError,
    ReservedEventTypeError,
)
from kinship.skeleton.memory.derived_state import JOURNAL_EVENT_TYPES

if TYPE_CHECKING:
    from kinship.skeleton.memory.database import Database
    from kinship.skeleton.memory.derived_state import DerivedStateStore
    from kinship.skeleton.memory.episodic import EpisodicStore
    from kinship.skeleton.memory.event_log import EventLog
    from kinship.skeleton.types import EventId, MemoryId, SubjectId

log = get_logger(__name__)

DEFAULT_RECENT = 50
DEFAULT_RECALL_K = 8


class KinshipMemory:
    """Event log + derived state + episodic store behind the ``MemoryBackend`` protocol."""

    def __init__(
        self,
        *,
        db: Database,
        events: EventLog,
        derived: DerivedStateStore,
        episodic: EpisodicStore,
    ) -> None:
        self._db = db
        self.events = events
        self.derived = derived
        self.episodic = episodic

    # ------------------------------------------------------------------ subjects
    async def create_subject(
        self, subject: Subject, *, source: EventSource, audit: AuditTrail
    ) -> DerivedState:
        return await self.derived.create_subject(subject, source=source, audit=audit)

    # ------------------------------------------------------------------ event log
    async def append_event(self, event: Event) -> EventId:
        if event.event_type in JOURNAL_EVENT_TYPES:
            msg = f"{event.event_type!r} is written only by the memory layer"
            raise ReservedEventTypeError(msg)
        return await self.events.append_event(event)

    async def get_event(self, event_id: EventId) -> StoredEvent | None:
        return await self.events.get_event(event_id)

    async def get_events(
        self,
        subject_id: SubjectId,
        since: datetime | None = None,
        *,
        event_types: Sequence[str] | None = None,
        limit: int = 500,
    ) -> list[StoredEvent]:
        return await self.events.get_events(subject_id, since, event_types=event_types, limit=limit)

    # ------------------------------------------------------------------ derived state
    async def get_derived_state(self, subject_id: SubjectId) -> DerivedState:
        return await self.derived.get_derived_state(subject_id)

    async def update_derived_state(
        self, subject_id: SubjectId, mutation: StateMutation
    ) -> DerivedState:
        return await self.derived.update_derived_state(subject_id, mutation)

    async def recompute_derived_state(self, subject_id: SubjectId) -> DerivedState:
        return await self.derived.recompute_derived_state(subject_id)

    # ------------------------------------------------------------------ episodic
    async def write_episodic(self, memory: EpisodicMemory) -> MemoryId:
        source = await self.events.get_event(memory.source_event_id)
        if source is None:
            raise EpisodicSourceError(f"source event {memory.source_event_id} does not exist")
        if source.subject_id != memory.subject_id:
            raise CrossSubjectReferenceError(
                f"memory {memory.memory_id} cites an event of another subject"
            )
        if source.event_type != memory.event_type:
            raise EpisodicSourceError(
                f"memory event_type {memory.event_type!r} != source {source.event_type!r}"
            )
        return await self.episodic.write_episodic(memory)

    async def recall_episodic(
        self, query: str, subject_id: SubjectId, k: int = DEFAULT_RECALL_K
    ) -> list[EpisodicMemory]:
        return await self.episodic.recall_episodic(query, subject_id, k)

    # ------------------------------------------------------------------ composite read
    async def load_subject(
        self,
        subject_id: SubjectId,
        *,
        recent: int = DEFAULT_RECENT,
        recall_query: str | None = None,
    ) -> SubjectState:
        with operation(log, "memory.load_subject", subject_id=str(subject_id)) as result:
            subject = await self.derived.get_subject(subject_id)
            derived = await self.derived.get_derived_state(subject_id)
            recent_events = await self.events.get_recent(subject_id, recent)
            recalled = (
                await self.episodic.recall_episodic(recall_query, subject_id, DEFAULT_RECALL_K)
                if recall_query
                else []
            )
            result.update(events=len(recent_events), recalled=len(recalled))
            return SubjectState(
                subject=subject,
                derived=derived,
                recent_events=tuple(recent_events),
                recalled=tuple(recalled),
            )

    async def close(self) -> None:
        await self.episodic.close()
        await self._db.dispose()
