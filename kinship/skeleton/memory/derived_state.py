"""Derived state: the current-state cache per subject, recomputable from the event log.

Spec: .kiro/specs/memory-tiers/requirements.md, section 3.

Every change is journaled. ``update_derived_state`` locks the subject row, checks the expected
version, applies the mutation with the pure reducer ``apply_mutation``, appends a
``derived_state_mutated`` event carrying the mutation, and updates the row, all in one
transaction. ``recompute_derived_state`` replays ``subject_created`` plus every journal event
through the same reducer, so ``recompute == current`` holds at every commit.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, Any, assert_never, cast

from pydantic import JsonValue
from sqlalchemy import CursorResult, select, update

from kinship.log import get_logger, operation
from kinship.skeleton.contracts import (
    AuditTrail,
    Citation,
    CloseFlag,
    DerivedState,
    Event,
    EventSource,
    Flag,
    MarkReflected,
    MergeSection,
    OpenFlag,
    SetSection,
    StateChange,
    StateMutation,
    StoredEvent,
    Subject,
)
from kinship.skeleton.errors import (
    InvalidMutationError,
    SubjectExistsError,
    SubjectNotFoundError,
    VersionConflictError,
)
from kinship.skeleton.memory.models import EventRow, SubjectRow
from kinship.skeleton.types import Clock, EventId, JsonObject, SubjectId, new_event_id

if TYPE_CHECKING:
    from kinship.skeleton.memory.database import Database
    from kinship.skeleton.memory.event_log import EventLog

log = get_logger(__name__)

SUBJECT_CREATED = "subject_created"
DERIVED_STATE_MUTATED = "derived_state_mutated"
JOURNAL_EVENT_TYPES = frozenset({SUBJECT_CREATED, DERIVED_STATE_MUTATED})
DEFAULT_MUTATE_ATTEMPTS = 3


# =========================================================================== pure reducer
def initial_state(subject: Subject, *, created_event_id: EventId) -> DerivedState:
    return DerivedState(
        subject_id=subject.subject_id,
        app_id=subject.app_id,
        profile=subject.profile,
        baseline={},
        current_plan={},
        open_flags=(),
        last_reflected_at=None,
        version=0,
        computed_through=created_event_id,
    )


def _apply_change(state: DerivedState, change: StateChange) -> DerivedState:
    match change:
        case SetSection(section=section, value=value):
            return state.model_copy(update={section: dict(value)})
        case MergeSection(section=section, value=value):
            current: JsonObject = getattr(state, section)
            return state.model_copy(update={section: {**current, **value}})
        case OpenFlag(flag=flag):
            kept = tuple(f for f in state.open_flags if f.flag_id != flag.flag_id)
            return state.model_copy(update={"open_flags": (*kept, flag)})
        case CloseFlag(flag_id=flag_id):
            if all(f.flag_id != flag_id for f in state.open_flags):
                msg = f"flag {flag_id!r} is not open"
                raise InvalidMutationError(msg)
            kept = tuple(f for f in state.open_flags if f.flag_id != flag_id)
            return state.model_copy(update={"open_flags": kept})
        case MarkReflected(at=at):
            if state.last_reflected_at is not None and at < state.last_reflected_at:
                msg = "last_reflected_at cannot move backwards"
                raise InvalidMutationError(msg)
            return state.model_copy(update={"last_reflected_at": at})
        case _:  # pragma: no cover - exhaustive over StateChange
            assert_never(change)


def apply_mutation(
    state: DerivedState, changes: Sequence[StateChange], *, journal_event_id: EventId
) -> DerivedState:
    """Apply ``changes`` in order. Pure: same inputs, same output; raises InvalidMutationError."""
    for change in changes:
        state = _apply_change(state, change)
    # Re-validate so a reducer bug can never persist a malformed state.
    return DerivedState.model_validate(
        {
            **state.model_dump(),
            "version": state.version + 1,
            "computed_through": journal_event_id,
        }
    )


def replay(events: Sequence[StoredEvent]) -> DerivedState:
    """Rebuild derived state from a subject's journal events in ``seq`` order."""
    journal = [e for e in events if e.event_type in JOURNAL_EVENT_TYPES]
    if not journal or journal[0].event_type != SUBJECT_CREATED:
        msg = "journal must start with subject_created"
        raise InvalidMutationError(msg)
    created = Subject.model_validate(journal[0].payload["subject"])
    state = initial_state(created, created_event_id=journal[0].event_id)
    for ev in journal[1:]:
        if ev.event_type == SUBJECT_CREATED:
            msg = "duplicate subject_created in journal"
            raise InvalidMutationError(msg)
        mutation = StateMutation.model_validate(ev.payload["mutation"])
        state = apply_mutation(state, mutation.changes, journal_event_id=ev.event_id)
    return state


# =========================================================================== row mapping
def _row_to_state(row: SubjectRow) -> DerivedState:
    return DerivedState.model_validate(
        {
            "subject_id": row.id,
            "app_id": row.app_id,
            "profile": row.profile,
            "baseline": row.baseline,
            "current_plan": row.current_plan,
            "open_flags": row.open_flags,
            "last_reflected_at": row.last_reflected_at,
            "version": row.version,
            "computed_through": row.computed_through,
        }
    )


def _state_columns(state: DerivedState) -> dict[str, Any]:
    dumped = state.model_dump(mode="json")
    return {
        "profile": dumped["profile"],
        "baseline": dumped["baseline"],
        "current_plan": dumped["current_plan"],
        "open_flags": dumped["open_flags"],
        "last_reflected_at": state.last_reflected_at,
        "version": state.version,
        "computed_through": state.computed_through,
    }


# =========================================================================== store
class DerivedStateStore:
    """Async repository over the ``subjects`` table. Writes always journal to the event log."""

    def __init__(self, db: Database, event_log: EventLog, clock: Clock) -> None:
        self._db = db
        self._events = event_log
        self._clock = clock

    async def create_subject(
        self, subject: Subject, *, source: EventSource, audit: AuditTrail
    ) -> DerivedState:
        with operation(log, "derived_state.create_subject", subject_id=str(subject.subject_id)):
            event_id = new_event_id()
            state = initial_state(subject, created_event_id=event_id)
            async with self._db.write() as session:
                if await session.get(SubjectRow, subject.subject_id) is not None:
                    raise SubjectExistsError(str(subject.subject_id))
                session.add(
                    SubjectRow(
                        id=subject.subject_id,
                        app_id=subject.app_id,
                        timezone=subject.timezone,
                        locale=subject.locale,
                        created_at=subject.created_at,
                        updated_at=self._clock.now(),
                        **_state_columns(state),
                    )
                )
                await session.flush()
                await self._events.append_within(
                    session,
                    Event(
                        event_id=event_id,
                        subject_id=subject.subject_id,
                        event_type=SUBJECT_CREATED,
                        timestamp=subject.created_at,
                        payload={"subject": subject.model_dump(mode="json")},
                        source=source,
                        audit=audit,
                    ),
                )
            return state

    async def get_subject(self, subject_id: SubjectId) -> Subject:
        with operation(log, "derived_state.get_subject", subject_id=str(subject_id)):
            async with self._db.read() as session:
                row = await session.get(SubjectRow, subject_id)
            if row is None:
                raise SubjectNotFoundError(str(subject_id))
            return Subject(
                subject_id=SubjectId(row.id),
                app_id=row.app_id,
                timezone=row.timezone,
                locale=row.locale,
                created_at=row.created_at,
                profile=row.profile,
            )

    async def get_derived_state(self, subject_id: SubjectId) -> DerivedState:
        with operation(log, "derived_state.get", subject_id=str(subject_id)) as result:
            async with self._db.read() as session:
                row = await session.get(SubjectRow, subject_id)
            if row is None:
                raise SubjectNotFoundError(str(subject_id))
            result["version"] = row.version
            return _row_to_state(row)

    async def update_derived_state(
        self, subject_id: SubjectId, mutation: StateMutation
    ) -> DerivedState:
        """Apply ``mutation`` atomically with its journal event.

        Raises SubjectNotFoundError, VersionConflictError, InvalidMutationError. On any error
        nothing is written.
        """
        with operation(
            log,
            "derived_state.update",
            subject_id=str(subject_id),
            expected_version=mutation.expected_version,
            changes=len(mutation.changes),
        ) as result:
            async with self._db.write() as session:
                row = (
                    await session.execute(
                        select(SubjectRow).where(SubjectRow.id == subject_id).with_for_update()
                    )
                ).scalar_one_or_none()
                if row is None:
                    raise SubjectNotFoundError(str(subject_id))
                if row.version != mutation.expected_version:
                    raise VersionConflictError(
                        f"subject {subject_id}: expected version {mutation.expected_version}, "
                        f"found {row.version}"
                    )
                journal_id = new_event_id()
                new_state = apply_mutation(
                    _row_to_state(row), mutation.changes, journal_event_id=journal_id
                )
                payload: dict[str, JsonValue] = {
                    "mutation": mutation.model_dump(mode="json"),
                    "from_version": mutation.expected_version,
                    "to_version": new_state.version,
                }
                await self._events.append_within(
                    session,
                    Event(
                        event_id=journal_id,
                        subject_id=subject_id,
                        event_type=DERIVED_STATE_MUTATED,
                        timestamp=mutation.timestamp,
                        payload=payload,
                        source=mutation.source,
                        audit=mutation.audit,
                        citations=_flag_citations(mutation.changes),
                        causation_id=mutation.caused_by,
                        correlation_id=mutation.correlation_id,
                    ),
                )
                updated = await session.execute(
                    update(SubjectRow)
                    .where(
                        SubjectRow.id == subject_id,
                        SubjectRow.version == mutation.expected_version,
                    )
                    .values(updated_at=self._clock.now(), **_state_columns(new_state))
                    .execution_options(synchronize_session=False)
                )
                # Defensive: the row lock above makes a lost update unreachable.
                if cast("CursorResult[Any]", updated).rowcount != 1:
                    raise VersionConflictError(f"subject {subject_id}: concurrent update")
            result["version"] = new_state.version
            return new_state

    async def mutate_state(
        self,
        subject_id: SubjectId,
        build: Callable[[DerivedState], Awaitable[StateMutation | None]],
        *,
        max_attempts: int = DEFAULT_MUTATE_ATTEMPTS,
    ) -> DerivedState:
        """Read-modify-write with optimistic retries.

        ``build`` receives the latest state and returns a mutation whose ``expected_version``
        equals that state's version, or None to make no change. On a version conflict the state
        is re-read and ``build`` runs again, up to ``max_attempts`` times.
        """
        for attempt in range(1, max_attempts + 1):
            state = await self.get_derived_state(subject_id)
            mutation = await build(state)
            if mutation is None:
                return state
            try:
                return await self.update_derived_state(subject_id, mutation)
            except VersionConflictError:
                log.info("derived_state.retry", subject_id=str(subject_id), attempt=attempt)
                if attempt == max_attempts:
                    raise
        msg = "max_attempts must be at least 1"
        raise ValueError(msg)

    async def recompute_derived_state(self, subject_id: SubjectId) -> DerivedState:
        """Replay the journal. Reads only; compare with ``get_derived_state`` to detect drift."""
        with operation(log, "derived_state.recompute", subject_id=str(subject_id)) as result:
            journal = await self._events.get_all_events(
                subject_id, event_types=sorted(JOURNAL_EVENT_TYPES)
            )
            if not journal:
                raise SubjectNotFoundError(str(subject_id))
            state = replay(journal)
            result["version"] = state.version
            return state

    async def journal_count(self, subject_id: SubjectId) -> int:
        """Number of journal events for a subject (equals ``version + 1``)."""
        async with self._db.read() as session:
            rows = await session.scalars(
                select(EventRow.id).where(
                    EventRow.subject_id == subject_id,
                    EventRow.event_type.in_(sorted(JOURNAL_EVENT_TYPES)),
                )
            )
            return len(rows.all())


def _flag_citations(changes: Sequence[StateChange]) -> tuple[Citation, ...]:
    """Opening a flag journals the flag's evidence as the event's citations.

    The event log then checks that every cited event exists for the same subject.
    """
    flags: list[Flag] = [c.flag for c in changes if isinstance(c, OpenFlag)]
    return tuple(cite for flag in flags for cite in flag.evidence)
