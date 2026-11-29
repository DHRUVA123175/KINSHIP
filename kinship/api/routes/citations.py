"""Citation resolution: ``GET /v1/subjects/{subject_id}/citations/resolve``.

Spec: .kiro/specs/api-backend/requirements.md, section 3.10, and citation-policy steering. The
frontend opens a citation's source through this route. Resolution is scoped to the subject:

* ``event``: the event must belong to the subject.
* ``tool_call``: the tool-call record must belong to the subject. Records are held by the tool
  registry in process memory, so a record from before a restart reports ``found: false``; the
  turn audit still carries the tool-call trace.
* ``document``: a ``kb://<app>/<path>@<version>#<anchor>`` URI for the subject's own app,
  resolved by the knowledge-base loader and truncated to ``DOCUMENT_LIMIT`` characters.

A citation that does not resolve returns 200 with ``found: false`` so the UI can say so plainly.
"""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from kinship.api.deps import (
    ApiRuntime,
    RuntimeDep,
    SubjectIdPath,
    accessible_subject,
    user_rate_limit,
)
from kinship.api.routes.audit import event_out
from kinship.api.schemas import CitationResolvedOut, DocumentOut, ToolCallOut
from kinship.api.security import Principal
from kinship.skeleton.contracts import Subject
from kinship.skeleton.types import EventId, ToolCallId

router = APIRouter(prefix="/v1/subjects", tags=["citations"])
CitationPrincipal = Annotated[Principal, Depends(user_rate_limit("default"))]
DOCUMENT_LIMIT = 4000
SourceIn = Literal["event", "tool_call", "document"]


def _uuid(ref: str) -> UUID | None:
    try:
        return UUID(ref)
    except ValueError:
        return None


def _document_parts(ref: str) -> tuple[str, str, str, str | None] | None:
    """Split ``kb://app/path@version#anchor`` into its parts, or None when malformed."""
    if not ref.startswith("kb://"):
        return None
    document, _, anchor = ref.removeprefix("kb://").partition("#")
    app_id, separator, versioned = document.partition("/")
    path, at, version = versioned.rpartition("@")
    if not separator or not at or not path or not version:
        return None
    return app_id, path, version, anchor or None


async def _resolve_event(runtime: ApiRuntime, subject: Subject, ref: str) -> CitationResolvedOut:
    event_uuid = _uuid(ref)
    event = None if event_uuid is None else await runtime.memory.get_event(EventId(event_uuid))
    if event is None or event.subject_id != subject.subject_id:
        return CitationResolvedOut(source="event", ref=ref, found=False)
    return CitationResolvedOut(source="event", ref=ref, found=True, event=event_out(event))


async def _resolve_tool_call(
    runtime: ApiRuntime, subject: Subject, ref: str
) -> CitationResolvedOut:
    call_uuid = _uuid(ref)
    record = (
        None if call_uuid is None else await runtime.turns.tools.get_record(ToolCallId(call_uuid))
    )
    if record is None or record.subject_id != subject.subject_id:
        return CitationResolvedOut(source="tool_call", ref=ref, found=False)
    return CitationResolvedOut(
        source="tool_call",
        ref=ref,
        found=True,
        tool_call=ToolCallOut(
            tool_call_id=record.tool_call_id,
            tool=record.tool,
            run_id=record.run_id,
            status=record.status.value,
            error=record.error,
            input=record.input,
            output=record.output,
            started_at=record.started_at,
            finished_at=record.finished_at,
        ),
    )


def _resolve_document(runtime: ApiRuntime, subject: Subject, ref: str) -> CitationResolvedOut:
    parts = _document_parts(ref)
    content = (
        runtime.turns.knowledge.resolve_document(ref)
        if parts is not None and parts[0] == subject.app_id
        else None
    )
    if parts is None or content is None:
        return CitationResolvedOut(source="document", ref=ref, found=False)
    app_id, path, version, anchor = parts
    return CitationResolvedOut(
        source="document",
        ref=ref,
        found=True,
        document=DocumentOut(
            uri=ref,
            app_id=app_id,
            path=path,
            version=version,
            anchor=anchor,
            content=content[:DOCUMENT_LIMIT],
            truncated=len(content) > DOCUMENT_LIMIT,
        ),
    )


@router.get(
    "/{subject_id}/citations/resolve",
    response_model=CitationResolvedOut,
    summary="Resolve a citation to its event, tool call, or knowledge-base document",
)
async def resolve_citation(
    subject_id: SubjectIdPath,
    principal: CitationPrincipal,
    runtime: RuntimeDep,
    source: Annotated[SourceIn, Query()],
    ref: Annotated[str, Query(min_length=1, max_length=500)],
) -> CitationResolvedOut:
    subject = await accessible_subject(runtime, principal, subject_id)
    if source == "event":
        return await _resolve_event(runtime, subject, ref)
    if source == "tool_call":
        return await _resolve_tool_call(runtime, subject, ref)
    return _resolve_document(runtime, subject, ref)
