"""Event log: append and read, hash chain, append-only enforcement, reference checks.

Spec: .kiro/specs/memory-tiers/requirements.md, sections 2 and 7.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import delete, insert, update
from sqlalchemy.exc import DBAPIError

from kinship.skeleton.contracts import Citation
from kinship.skeleton.errors import (
    CitationUnresolvedError,
    CrossSubjectReferenceError,
    ReservedEventTypeError,
    SubjectNotFoundError,
)
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.memory.database import Database
from kinship.skeleton.memory.event_log import GENESIS_HASH, EventLog, verify_chain
from kinship.skeleton.memory.models import EventRow
from kinship.skeleton.types import new_event_id, new_subject_id
from tests.support import SYSTEM, T0, audit, make_event, make_subject, rich_audit


async def test_append_and_retrieve_round_trip(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    event = make_event(subject.subject_id, trail=rich_audit())

    event_id = await memory.append_event(event)
    stored = await memory.get_event(event_id)

    assert stored is not None
    assert stored.model_dump(include=set(type(event).model_fields)) == event.model_dump()
    assert stored.seq == 2  # seq 1 is subject_created
    assert stored.recorded_at is not None


async def test_audit_trail_is_stored_with_truncated_prompt(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    event_id = await memory.append_event(make_event(subject.subject_id, trail=rich_audit()))

    stored = await memory.get_event(event_id)

    assert stored is not None
    [exchange] = stored.audit.llm_exchanges
    assert len(exchange.prompt) <= 4000
    assert exchange.prompt.endswith("chars]")
    assert stored.audit.worker == "med_safety"
    assert stored.audit.tool_calls[0].tool == "rxnorm_lookup"
    assert stored.audit.duration_ms == 1000.0


async def test_seq_is_gapless_and_chain_verifies(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    for i in range(5):
        await memory.append_event(make_event(subject.subject_id, at=T0 + timedelta(hours=i)))

    events = await memory.get_events(subject.subject_id)

    assert [e.seq for e in events] == [1, 2, 3, 4, 5, 6]
    assert events[0].prev_hash == GENESIS_HASH
    assert verify_chain(events).ok
    assert (await memory.events.verify_subject_chain(subject.subject_id)).ok


async def test_concurrent_appends_stay_gapless(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())

    await asyncio.gather(*(memory.append_event(make_event(subject.subject_id)) for _ in range(20)))

    events = await memory.get_events(subject.subject_id)
    assert [e.seq for e in events] == list(range(1, 22))
    assert verify_chain(events).ok


async def test_tampering_breaks_the_chain(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    for _ in range(3):
        await memory.append_event(make_event(subject.subject_id))
    events = await memory.get_events(subject.subject_id)

    edited = list(events)
    edited[2] = edited[2].model_copy(update={"payload": {"code": "SYN_EDITED"}})
    dropped = [events[0], *events[2:]]

    assert verify_chain(edited).first_bad_seq == 3
    assert verify_chain(edited).reason == "hash mismatch"
    assert not verify_chain(dropped).ok


@pytest.mark.parametrize("statement", ["update", "delete"])
async def test_database_rejects_update_and_delete(
    memory: KinshipMemory, database: Database, statement: str
) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    event_id = await memory.append_event(make_event(subject.subject_id))
    stmt = (
        update(EventRow).where(EventRow.id == event_id).values(event_type="tampered")
        if statement == "update"
        else delete(EventRow).where(EventRow.id == event_id)
    )

    with pytest.raises(DBAPIError, match="append-only"):
        async with database.write() as session:
            await session.execute(stmt)

    stored = await memory.get_event(event_id)
    assert stored is not None
    assert stored.event_type == "symptom_reported"


def test_repositories_expose_no_mutation_methods() -> None:
    for cls in (EventLog, KinshipMemory):
        names = {n for n in dir(cls) if not n.startswith("_")}
        assert not {n for n in names if n.startswith(("update_event", "delete", "remove"))}


async def test_read_session_is_read_only(memory: KinshipMemory, database: Database) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())

    with pytest.raises(DBAPIError):
        async with database.read() as session:
            await session.execute(
                insert(EventRow).values(
                    id=new_event_id(),
                    subject_id=subject.subject_id,
                    seq=99,
                    timestamp=T0,
                    recorded_at=T0,
                    event_type="sneaky",
                    payload={},
                    source="system:test",
                    audit={},
                    citations=[],
                    prev_hash=GENESIS_HASH,
                    hash=GENESIS_HASH,
                )
            )


async def test_journal_event_types_are_reserved(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())

    for reserved in ("subject_created", "derived_state_mutated"):
        with pytest.raises(ReservedEventTypeError):
            await memory.append_event(make_event(subject.subject_id, event_type=reserved))


async def test_unknown_subject_is_rejected(memory: KinshipMemory) -> None:
    with pytest.raises(SubjectNotFoundError):
        await memory.append_event(make_event(new_subject_id()))


async def test_citations_must_resolve_within_the_same_subject(memory: KinshipMemory) -> None:
    mine, theirs = make_subject(), make_subject()
    for s in (mine, theirs):
        await memory.create_subject(s, source=SYSTEM, audit=audit())
    their_event = await memory.append_event(make_event(theirs.subject_id))

    with pytest.raises(CitationUnresolvedError):
        await memory.append_event(
            make_event(mine.subject_id, citations=[Citation.to_event(new_event_id(), at=T0)])
        )
    with pytest.raises(CrossSubjectReferenceError):
        await memory.append_event(
            make_event(mine.subject_id, citations=[Citation.to_event(their_event, at=T0)])
        )
    with pytest.raises(CrossSubjectReferenceError):
        await memory.append_event(make_event(mine.subject_id, causation_id=their_event))


async def test_reads_never_return_another_subjects_events(memory: KinshipMemory) -> None:
    a, b = make_subject(), make_subject()
    for s in (a, b):
        await memory.create_subject(s, source=SYSTEM, audit=audit())
        await memory.append_event(make_event(s.subject_id))

    events = await memory.get_events(a.subject_id)

    assert {e.subject_id for e in events} == {a.subject_id}


async def test_filters_by_time_and_type(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    await memory.append_event(make_event(subject.subject_id, at=T0 + timedelta(days=1)))
    await memory.append_event(
        make_event(subject.subject_id, event_type="vital_recorded", at=T0 + timedelta(days=2))
    )

    since = await memory.get_events(subject.subject_id, T0 + timedelta(days=2))
    vitals = await memory.events.get_events_by_type(subject.subject_id, "vital_recorded")

    assert [e.event_type for e in since] == ["vital_recorded"]
    assert [e.event_type for e in vitals] == ["vital_recorded"]


async def test_timeline_orders_by_world_time_not_arrival(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    friday = await memory.append_event(make_event(subject.subject_id, at=T0 + timedelta(days=4)))
    tuesday_reported_late = await memory.append_event(
        make_event(subject.subject_id, at=T0 + timedelta(days=1))
    )

    timeline = await memory.events.get_event_timeline(
        subject.subject_id, T0 + timedelta(hours=1), T0 + timedelta(days=7)
    )

    assert [e.event_id for e in timeline] == [tuesday_reported_late, friday]
    assert timeline[0].seq > timeline[1].seq
