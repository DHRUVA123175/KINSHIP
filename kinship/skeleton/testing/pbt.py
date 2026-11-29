"""Builders for property-based tests that drive production workers, verifiers, and nodes.

Spec: .kiro/pbt/README.md. Everything here is in memory and synthetic: subject states are built
directly (no database), tools are the deterministic mock registry, and the clock is fixed. Each
Hypothesis example gets fresh objects, so properties cannot leak state between examples.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Coroutine, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, cast, override

from langchain_core.language_models.fake_chat_models import FakeListChatModel

from kinship.skeleton.contracts import (
    AuditTrail,
    DerivedState,
    EventSource,
    EventSourceKind,
    PlanStep,
    StoredEvent,
    Subject,
    SubjectState,
    ToolRegistry,
    WorkerContext,
)
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.knowledge.models import DoseRangeEntry, DrugInteractionEntry, TeachBackRubric
from kinship.skeleton.testing.reference import FixedClock
from kinship.skeleton.types import (
    EventId,
    JsonObject,
    SubjectId,
    new_event_id,
    new_plan_id,
    new_run_id,
    new_subject_id,
)

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
ZERO_HASH = "0" * 64


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    """Run one coroutine to completion from a synchronous Hypothesis test."""
    return asyncio.run(coro)


def stored_event(
    subject_id: SubjectId,
    *,
    seq: int,
    event_type: str = "user_turn",
    payload: JsonObject | None = None,
    at: datetime = T0,
    source: EventSourceKind = EventSourceKind.USER,
    event_id: EventId | None = None,
) -> StoredEvent:
    """A stored event with a well-formed (not chain-verified) hash."""
    digest = hashlib.sha256(f"{subject_id}:{seq}".encode()).hexdigest()
    return StoredEvent(
        event_id=event_id or new_event_id(),
        subject_id=subject_id,
        event_type=event_type,
        timestamp=at,
        payload=payload or {},
        source=EventSource(kind=source, name="pbt"),
        audit=AuditTrail.instant(at, node="pbt"),
        seq=seq,
        recorded_at=at,
        prev_hash=ZERO_HASH,
        hash=digest,
    )


def subject_state(
    *,
    app_id: str = "a_family_caregiver",
    events: Sequence[Mapping[str, object]] = (),
    profile: JsonObject | None = None,
    locale: str = "en-US",
    subject_id: SubjectId | None = None,
) -> SubjectState:
    """A loaded subject with the given profile and events (oldest first).

    Each mapping in ``events`` may set ``event_type``, ``payload``, and ``source``.
    """
    sid = subject_id or new_subject_id()
    subject = Subject(
        subject_id=sid,
        app_id=app_id,
        timezone="UTC",
        locale=locale,
        created_at=T0 - timedelta(days=1),
        profile=profile or {},
    )
    stored = [
        stored_event(
            sid,
            seq=index + 2,
            event_type=str(spec.get("event_type", "user_turn")),
            payload=_payload(spec.get("payload")),
            source=_source(spec.get("source")),
            at=T0 + timedelta(minutes=index),
        )
        for index, spec in enumerate(events)
    ]
    derived = DerivedState(
        subject_id=sid,
        app_id=app_id,
        profile=profile or {},
        baseline={},
        current_plan={},
        open_flags=(),
        last_reflected_at=None,
        version=len(stored) + 1,
        computed_through=stored[-1].event_id if stored else new_event_id(),
    )
    return SubjectState(subject=subject, derived=derived, recent_events=tuple(stored))


def _payload(value: object) -> JsonObject:
    return (
        cast("JsonObject", dict(cast("Mapping[str, Any]", value)))
        if isinstance(value, Mapping)
        else {}
    )


def _source(value: object) -> EventSourceKind:
    return value if isinstance(value, EventSourceKind) else EventSourceKind.USER


def worker_context(
    state: SubjectState,
    tools: ToolRegistry,
    *,
    worker: str,
    attempt: int = 1,
    inputs: JsonObject | None = None,
) -> WorkerContext:
    """A context for one attempt at one plan step, with a fixed clock and a stub model."""
    clock = FixedClock(T0 + timedelta(hours=1))
    return WorkerContext(
        run_id=new_run_id(),
        app_id=state.subject.app_id,
        subject_id=state.subject.subject_id,
        plan_id=new_plan_id(),
        step=PlanStep(
            step_id=f"{worker}_step", worker=worker, goal="Property test step.", inputs=inputs or {}
        ),
        attempt=attempt,
        tools=tools,
        llm=FakeListChatModel(responses=["pass"]),
        clock=clock,
        token_budget=4000,
        deadline=clock.now() + timedelta(seconds=30),
    )


class StaticKB(KBLoader):
    """A knowledge base held in memory, for synthetic property-test tables.

    Documents not given here fall back to the real reviewed KB files.
    """

    def __init__(
        self,
        *,
        interactions: Mapping[str, tuple[DrugInteractionEntry, ...]] | None = None,
        dose_ranges: Mapping[str, tuple[DoseRangeEntry, ...]] | None = None,
        rubrics: Mapping[tuple[str, str], TeachBackRubric] | None = None,
    ) -> None:
        super().__init__()
        self._interactions = dict(interactions or {})
        self._dose_ranges = dict(dose_ranges or {})
        self._rubrics = dict(rubrics or {})

    @override
    def load_drug_interactions(self, app_id: str) -> tuple[DrugInteractionEntry, ...]:
        if app_id in self._interactions:
            return self._interactions[app_id]
        return super().load_drug_interactions(app_id)

    @override
    def load_dose_ranges(self, app_id: str) -> tuple[DoseRangeEntry, ...]:
        if app_id in self._dose_ranges:
            return self._dose_ranges[app_id]
        return super().load_dose_ranges(app_id)

    @override
    def load_teach_back_rubric(self, app_id: str, topic: str) -> TeachBackRubric:
        if (app_id, topic) in self._rubrics:
            return self._rubrics[(app_id, topic)]
        return super().load_teach_back_rubric(app_id, topic)
