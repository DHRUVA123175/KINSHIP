"""Audit routes: a subject's event log (paged, with optional hash-chain check) and a turn's events.

Spec: .kiro/specs/api-backend/requirements.md, section 3.7. The event log is the source of truth;
these routes read it through ``EventLog`` read-only sessions.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from kinship.api.deps import (
    ApiRuntime,
    RuntimeDep,
    SubjectIdPath,
    TurnIdPath,
    accessible_subject,
    accessible_turn,
    user_rate_limit,
)
from kinship.api.schemas import ChainOut, EventOut, SubjectAuditOut, TurnAuditOut, TurnOut
from kinship.api.security import Principal
from kinship.api.store import TurnRecord
from kinship.skeleton.contracts import StoredEvent
from kinship.skeleton.types import SubjectId

router = APIRouter(tags=["audit"])
AuditPrincipal = Annotated[Principal, Depends(user_rate_limit("default"))]


def event_out(event: StoredEvent) -> EventOut:
    return EventOut(
        event_id=event.event_id,
        seq=event.seq,
        event_type=event.event_type,
        timestamp=event.timestamp,
        recorded_at=event.recorded_at,
        source_kind=event.source.kind.value,
        source_name=event.source.name,
        correlation_id=event.correlation_id,
        causation_id=event.causation_id,
        citations=list(event.citations),
        payload=event.payload,
        hash=event.hash,
        prev_hash=event.prev_hash,
    )


def turn_out(turn: TurnRecord) -> TurnOut:
    return TurnOut(
        turn_id=turn.turn_id,
        subject_id=turn.subject_id,
        app_id=turn.app_id,
        channel=turn.channel,
        origin=turn.origin,
        status=turn.status,
        error_code=turn.error_code,
        created_at=turn.created_at,
        updated_at=turn.updated_at,
    )


@router.get(
    "/v1/subjects/{subject_id}/audit",
    response_model=SubjectAuditOut,
    summary="A subject's event log, oldest first",
)
async def subject_audit(
    *,
    subject_id: SubjectIdPath,
    principal: AuditPrincipal,
    runtime: RuntimeDep,
    after_seq: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    event_type: Annotated[list[str] | None, Query(max_length=20)] = None,
    verify_chain: Annotated[bool, Query()] = False,
    tail: Annotated[
        int | None,
        Query(ge=1, le=500, description="Return only the last N events (ignores after_seq)."),
    ] = None,
) -> SubjectAuditOut:
    subject = await accessible_subject(runtime, principal, subject_id)
    if tail is not None and event_type is None:
        events = await runtime.memory.events.get_recent(subject.subject_id, tail)
        return SubjectAuditOut(
            subject_id=subject.subject_id,
            events=[event_out(e) for e in events],
            next_after_seq=None,
            chain=await _chain(runtime, subject.subject_id) if verify_chain else None,
        )
    events = await runtime.memory.events.get_events(
        subject.subject_id, event_types=event_type, after_seq=after_seq, limit=limit
    )
    if tail is not None:
        events = events[-tail:]
    return SubjectAuditOut(
        subject_id=subject.subject_id,
        events=[event_out(e) for e in events],
        next_after_seq=events[-1].seq if tail is None and len(events) == limit else None,
        chain=await _chain(runtime, subject.subject_id) if verify_chain else None,
    )


async def _chain(runtime: ApiRuntime, subject_id: SubjectId) -> ChainOut:
    result = await runtime.memory.events.verify_subject_chain(subject_id)
    return ChainOut(ok=result.ok, checked=result.checked, first_bad_seq=result.first_bad_seq)


@router.get(
    "/v1/turns/{turn_id}/audit",
    response_model=TurnAuditOut,
    summary="The turn record and every event its run wrote",
)
async def turn_audit(
    turn_id: TurnIdPath, principal: AuditPrincipal, runtime: RuntimeDep
) -> TurnAuditOut:
    turn = await accessible_turn(runtime, principal, turn_id)
    events = await runtime.memory.events.get_events_by_correlation(turn.subject_id, turn.turn_id)
    return TurnAuditOut(turn=turn_out(turn), events=[event_out(e) for e in events])
