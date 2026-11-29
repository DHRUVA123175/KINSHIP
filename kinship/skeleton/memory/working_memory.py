"""Working memory: the per-run LangGraph state.

Spec: .kiro/specs/memory-tiers/requirements.md, section 4,
and .kiro/specs/outer-graph/requirements.md, section 3.

Working memory lives only in LangGraph graph state. It is checkpointed by the async saver so a
run can pause at a HITL gate and resume, but it is never written to the event log or derived
tables as fact: anything that matters after the run becomes an event via the memory writer.

Fields that several nodes write in parallel use reducers, so fan-in is deterministic:

* ``worker_results``: keyed by step id; a write replaces an entry only with a higher attempt.
* ``verifications``, ``hitl_decisions``, ``audit_spans``: append.
* ``citations``: append, deduplicated by ``(source, ref, locator)``.
"""

# No ``from __future__ import annotations`` here: TypedDict must see ``Required`` and the
# reducer ``Annotated`` metadata as real objects at class creation, or every key becomes
# optional and LangGraph loses the reducers.
from collections.abc import Mapping, Sequence
from typing import Annotated, Literal, Required, TypedDict

from pydantic import Field, JsonValue

from kinship.skeleton.contracts import (
    Citation,
    Claim,
    InboundEvent,
    Plan,
    Verification,
    WorkerResult,
)
from kinship.skeleton.types import Frozen, RunId, SubjectId, UtcDatetime


class HitlDecision(Frozen):
    """A human's answer to a HITL interrupt.

    Spec: .kiro/specs/hitl-interrupts/requirements.md, section 3.
    """

    request_id: str = Field(min_length=1, max_length=100)
    option: str = Field(min_length=1, max_length=100)
    decided_by: str = Field(min_length=1, max_length=200)
    edited_action: dict[str, JsonValue] | None = None
    reason: str | None = Field(default=None, max_length=2000)
    decided_at: UtcDatetime


class AuditSpan(Frozen):
    """One node execution, mirrored to the trace backend and the audit_log table."""

    span_id: str = Field(min_length=1, max_length=64)
    node: str = Field(min_length=1, max_length=100)
    status: Literal["ok", "error", "interrupted"]
    started_at: UtcDatetime
    finished_at: UtcDatetime
    error: str | None = Field(default=None, max_length=1000)


def merge_worker_results(
    current: Mapping[str, WorkerResult], update: Mapping[str, WorkerResult]
) -> dict[str, WorkerResult]:
    """Keep, per step, the result with the highest attempt. Equal attempts must be identical."""
    merged = dict(current)
    for step_id, incoming in update.items():
        existing = merged.get(step_id)
        if existing is None or incoming.attempt > existing.attempt:
            merged[step_id] = incoming
        elif incoming.attempt == existing.attempt and incoming != existing:
            msg = f"conflicting results for step {step_id} attempt {incoming.attempt}"
            raise ValueError(msg)
    return merged


def append_items[T](current: Sequence[T], update: Sequence[T]) -> list[T]:
    return [*current, *update]


def merge_citations(current: Sequence[Citation], update: Sequence[Citation]) -> list[Citation]:
    seen = {(c.source, c.ref, c.locator) for c in current}
    merged = list(current)
    for c in update:
        key = (c.source, c.ref, c.locator)
        if key not in seen:
            seen.add(key)
            merged.append(c)
    return merged


class WorkingMemory(TypedDict, total=False):
    """LangGraph state schema for one run. Only ``run_id``, ``subject_id``, ``current_event``
    are required; nodes fill the rest as the run progresses."""

    run_id: Required[RunId]
    subject_id: Required[SubjectId]
    current_event: Required[InboundEvent]
    plan: Plan | None
    worker_results: Annotated[dict[str, WorkerResult], merge_worker_results]
    verifications: Annotated[list[Verification], append_items]
    aggregated_output: tuple[Claim, ...] | None
    citations: Annotated[list[Citation], merge_citations]
    hitl_decisions: Annotated[list[HitlDecision], append_items]
    audit_spans: Annotated[list[AuditSpan], append_items]
