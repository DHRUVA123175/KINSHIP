"""Derived state: journaling, optimistic concurrency, recomputation from the log.

Spec: .kiro/specs/memory-tiers/requirements.md, section 3.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import JsonValue

from kinship.skeleton.contracts import (
    Citation,
    CloseFlag,
    DerivedSection,
    DerivedState,
    EscalationLevel,
    Flag,
    MarkReflected,
    MergeSection,
    OpenFlag,
    SetSection,
    StateChange,
    StateMutation,
)
from kinship.skeleton.errors import (
    CrossSubjectReferenceError,
    InvalidMutationError,
    SubjectExistsError,
    VersionConflictError,
)
from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.memory.derived_state import (
    DERIVED_STATE_MUTATED,
    SUBJECT_CREATED,
    apply_mutation,
    initial_state,
)
from kinship.skeleton.types import EventId, new_event_id, new_run_id
from tests.support import SYSTEM, T0, audit, make_event, make_mutation, make_subject


def _flag(
    flag_id: str, evidence: EventId, level: EscalationLevel = EscalationLevel.ROUTINE
) -> Flag:
    return Flag(
        flag_id=flag_id,
        code="SYN_FLAG",
        level=level,
        opened_at=T0,
        evidence=(Citation.to_event(evidence, at=T0),),
    )


async def test_create_subject_journals_subject_created(memory: KinshipMemory) -> None:
    subject = make_subject()

    state = await memory.create_subject(subject, source=SYSTEM, audit=audit())

    events = await memory.get_events(subject.subject_id)
    assert state.version == 0
    assert [e.event_type for e in events] == [SUBJECT_CREATED]
    assert state.computed_through == events[0].event_id
    assert await memory.get_derived_state(subject.subject_id) == state
    with pytest.raises(SubjectExistsError):
        await memory.create_subject(subject, source=SYSTEM, audit=audit())


async def test_update_journals_before_state_changes(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    run_id = new_run_id()
    mutation = make_mutation(
        0, SetSection(section="current_plan", value={"goals": ["synthetic"]})
    ).model_copy(update={"correlation_id": run_id})

    state = await memory.update_derived_state(subject.subject_id, mutation)

    journal = await memory.get_events(subject.subject_id, event_types=[DERIVED_STATE_MUTATED])
    assert state.version == 1
    assert state.current_plan == {"goals": ["synthetic"]}
    assert len(journal) == 1
    assert journal[0].correlation_id == run_id
    assert journal[0].event_id == state.computed_through
    assert StateMutation.model_validate(journal[0].payload["mutation"]) == mutation
    assert journal[0].payload["to_version"] == 1


async def test_stale_version_is_rejected_and_writes_nothing(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    change = MergeSection(section="baseline", value={"weight_kg_median": 70.0})
    await memory.update_derived_state(subject.subject_id, make_mutation(0, change))
    before = await memory.get_events(subject.subject_id)

    with pytest.raises(VersionConflictError):
        await memory.update_derived_state(subject.subject_id, make_mutation(0, change))

    assert await memory.get_events(subject.subject_id) == before
    assert (await memory.get_derived_state(subject.subject_id)).version == 1


async def test_concurrent_writers_with_same_version_one_wins(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())

    outcomes = await asyncio.gather(
        *(
            memory.update_derived_state(
                subject.subject_id,
                make_mutation(0, MergeSection(section="profile", value={"writer": i})),
            )
            for i in range(8)
        ),
        return_exceptions=True,
    )

    wins = [o for o in outcomes if isinstance(o, DerivedState)]
    conflicts = [o for o in outcomes if isinstance(o, VersionConflictError)]
    assert len(wins) == 1
    assert len(conflicts) == 7
    assert await memory.derived.journal_count(subject.subject_id) == 2


async def test_invalid_mutation_writes_nothing(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    before = await memory.get_events(subject.subject_id)

    with pytest.raises(InvalidMutationError):
        await memory.update_derived_state(
            subject.subject_id, make_mutation(0, CloseFlag(flag_id="never_opened", reason="x"))
        )

    assert await memory.get_events(subject.subject_id) == before


async def test_flag_evidence_must_belong_to_the_subject(memory: KinshipMemory) -> None:
    mine, theirs = make_subject(), make_subject()
    for s in (mine, theirs):
        await memory.create_subject(s, source=SYSTEM, audit=audit())
    their_event = await memory.append_event(make_event(theirs.subject_id))

    with pytest.raises(CrossSubjectReferenceError):
        await memory.update_derived_state(
            mine.subject_id, make_mutation(0, OpenFlag(flag=_flag("f1", their_event)))
        )


async def test_recompute_matches_current_state(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    evidence = await memory.append_event(make_event(subject.subject_id))
    changes: list[StateChange] = [
        SetSection(section="current_plan", value={"meds": ["syn-0001"]}),
        OpenFlag(flag=_flag("weight_drift", evidence)),
        MergeSection(section="baseline", value={"weight_kg_median": 71.2}),
        OpenFlag(flag=_flag("weight_drift", evidence, EscalationLevel.URGENT)),
        MarkReflected(at=T0 + timedelta(days=7)),
        CloseFlag(flag_id="weight_drift", reason="resolved at visit"),
    ]
    for version, change in enumerate(changes):
        await memory.update_derived_state(subject.subject_id, make_mutation(version, change))

    current = await memory.get_derived_state(subject.subject_id)

    assert await memory.recompute_derived_state(subject.subject_id) == current
    assert current.version == len(changes)
    assert current.open_flags == ()


async def test_mutate_state_retries_after_a_conflict(memory: KinshipMemory) -> None:
    subject = make_subject()
    await memory.create_subject(subject, source=SYSTEM, audit=audit())
    attempts: list[int] = []

    async def build(state: DerivedState) -> StateMutation:
        attempts.append(state.version)
        if len(attempts) == 1:  # a competing writer lands between our read and our write
            await memory.update_derived_state(
                subject.subject_id,
                make_mutation(state.version, MergeSection(section="profile", value={"x": 1})),
            )
        return make_mutation(state.version, MergeSection(section="profile", value={"y": 2}))

    state = await memory.derived.mutate_state(subject.subject_id, build)

    assert attempts == [0, 1]
    assert state.version == 2
    assert state.profile["x"] == 1
    assert state.profile["y"] == 2


# --------------------------------------------------------------------------- pure reducer
SECTIONS: st.SearchStrategy[DerivedSection] = st.sampled_from(
    ["profile", "baseline", "current_plan"]
)
JSON_LEAF: st.SearchStrategy[JsonValue] = (
    st.integers(-100, 100) | st.text(max_size=5) | st.booleans()
)
JSON_OBJ: st.SearchStrategy[dict[str, JsonValue]] = st.dictionaries(
    st.sampled_from(["a", "b", "c", "d"]), JSON_LEAF, max_size=3
)
FLAG_IDS = st.sampled_from(["f1", "f2", "f3"])
EVIDENCE = new_event_id()


@st.composite
def changes(draw: st.DrawFn) -> StateChange:
    kind = draw(st.sampled_from(["set", "merge", "open", "close"]))
    if kind == "set":
        return SetSection(section=draw(SECTIONS), value=draw(JSON_OBJ))
    if kind == "merge":
        return MergeSection(section=draw(SECTIONS), value=draw(JSON_OBJ.filter(bool)))
    if kind == "open":
        return OpenFlag(flag=_flag(draw(FLAG_IDS), EVIDENCE))
    return CloseFlag(flag_id=draw(FLAG_IDS), reason="synthetic")


def _fold(state: DerivedState, batches: list[list[StateChange]]) -> DerivedState | None:
    for batch in batches:
        try:
            state = apply_mutation(state, batch, journal_event_id=new_event_id())
        except InvalidMutationError:
            return None
    return state


@given(st.lists(st.lists(changes(), min_size=1, max_size=3), max_size=8))
def test_reducer_batching_does_not_change_the_result(batches: list[list[StateChange]]) -> None:
    """Applying changes as many mutations or one mutation yields the same content."""
    start = initial_state(make_subject(), created_event_id=new_event_id())
    many = _fold(start, batches)
    flat = [c for b in batches for c in b]
    one = _fold(start, [flat]) if flat else start
    if many is None or one is None:
        assert many is None
        assert one is None
        return
    exclude = {"version", "computed_through"}
    assert many.model_dump(exclude=exclude) == one.model_dump(exclude=exclude)
    assert many.version == len(batches)


@given(st.lists(changes(), max_size=12))
def test_open_flags_match_a_set_model(sequence: list[StateChange]) -> None:
    state = initial_state(make_subject(), created_event_id=new_event_id())
    model: set[str] = set()
    for change in sequence:
        try:
            state = apply_mutation(state, [change], journal_event_id=new_event_id())
        except InvalidMutationError:
            assert isinstance(change, CloseFlag)
            assert change.flag_id not in model
            continue
        if isinstance(change, OpenFlag):
            model.add(change.flag.flag_id)
        elif isinstance(change, CloseFlag):
            model.discard(change.flag_id)
    assert {f.flag_id for f in state.open_flags} == model
