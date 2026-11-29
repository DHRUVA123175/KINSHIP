"""Reflection routes: a subject's ``reflection_recorded`` events, newest first.

Spec: .kiro/specs/api-backend/requirements.md, section 3.6. ``ref_id`` is the event id of the
reflection, so every report links back to the audited event and its citations.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query

from kinship.api.deps import RuntimeDep, SubjectIdPath, accessible_subject, user_rate_limit
from kinship.api.errors import not_found
from kinship.api.schemas import ReflectionListOut, ReflectionOut
from kinship.api.security import Principal
from kinship.skeleton.contracts import StoredEvent
from kinship.skeleton.types import EventId

router = APIRouter(prefix="/v1/subjects", tags=["reflections"])
ReflectionPrincipal = Annotated[Principal, Depends(user_rate_limit("default"))]
REFLECTION_EVENT = "reflection_recorded"


def reflection_out(event: StoredEvent) -> ReflectionOut:
    return ReflectionOut(
        reflection_id=event.event_id,
        subject_id=event.subject_id,
        recorded_at=event.recorded_at,
        run_id=event.correlation_id,
        report=event.payload,
        citations=list(event.citations),
    )


@router.get(
    "/{subject_id}/reflections",
    response_model=ReflectionListOut,
    summary="Reflections for a subject, newest first",
)
async def list_reflections(
    subject_id: SubjectIdPath,
    principal: ReflectionPrincipal,
    runtime: RuntimeDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ReflectionListOut:
    subject = await accessible_subject(runtime, principal, subject_id)
    events = await runtime.memory.events.get_all_events(
        subject.subject_id, event_types=[REFLECTION_EVENT]
    )
    newest = list(reversed(events))[:limit]
    return ReflectionListOut(items=[reflection_out(e) for e in newest])


@router.get(
    "/{subject_id}/reflections/{ref_id}",
    response_model=ReflectionOut,
    summary="One reflection",
)
async def get_reflection(
    subject_id: SubjectIdPath,
    ref_id: Annotated[UUID, Path(description="Reflection event id")],
    principal: ReflectionPrincipal,
    runtime: RuntimeDep,
) -> ReflectionOut:
    subject = await accessible_subject(runtime, principal, subject_id)
    event = await runtime.memory.get_event(EventId(ref_id))
    if (
        event is None
        or event.subject_id != subject.subject_id
        or event.event_type != REFLECTION_EVENT
    ):
        raise not_found("reflection_not_found", "Reflection not found.")
    return reflection_out(event)
