"""SSE route: ``GET /v1/turns/{turn_id}/stream``.

Spec: .kiro/specs/api-backend/requirements.md, section 3.4. Event types are ``token``,
``tool_call``, ``worker_start``, ``worker_end``, ``verification``, ``citation``, ``hitl_pause``,
``hitl_resume``, ``audit``, and ``done``. Every event has an integer ``id``; reconnecting with
``Last-Event-ID`` resumes after it. The stream ends after ``done``, whose ``status`` is ``paused``,
``completed``, or ``failed``. When the live buffer is gone (process restart or retention expiry)
the route replays a summary from durable state: the pending decision for a paused turn, or the
``run_completed`` audit event and its citations for a finished one.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query
from sse_starlette import EventSourceResponse, ServerSentEvent

from kinship.api.deps import ApiRuntime, RuntimeDep, TurnIdPath, accessible_turn, user_rate_limit
from kinship.api.runtime import TurnEvent, TurnEventType
from kinship.api.security import Principal
from kinship.api.store import TurnRecord
from kinship.skeleton.contracts import Citation
from kinship.skeleton.nodes.citation_builder import citation_code
from kinship.skeleton.types import JsonObject

router = APIRouter(prefix="/v1/turns", tags=["streams"])
StreamPrincipal = Annotated[Principal, Depends(user_rate_limit("streams"))]


def _sse(event: TurnEvent) -> ServerSentEvent:
    return ServerSentEvent(data=json.dumps(event.data), event=event.type, id=str(event.seq))


async def _replay(runtime: ApiRuntime, turn: TurnRecord) -> list[TurnEvent]:
    """Rebuild a minimal event sequence from the checkpoint and the event log."""
    items: list[tuple[TurnEventType, JsonObject]] = []
    if turn.status == "paused":
        for decision in await runtime.turns.pending_decisions(turn):
            payload = decision.payload
            items.append(
                (
                    "hitl_pause",
                    {
                        "decision_id": decision.decision_id,
                        "kind": str(payload.get("kind", "")),
                        "request_id": str(payload.get("request_id", "")),
                        "options": payload.get("options", []),
                        "summary": str(payload.get("summary", "")),
                        "evidence": payload.get("evidence", []),
                    },
                )
            )
        items.append(("done", {"status": "paused", "replayed": True}))
    elif turn.status == "completed":
        events = await runtime.memory.events.get_events_by_correlation(
            turn.subject_id, turn.turn_id, event_types=["run_completed"]
        )
        response_text = ""
        for event in events:
            items.append(
                ("audit", {"event_id": str(event.event_id), "event_type": event.event_type})
            )
            for citation in event.citations:
                items.append(("citation", _citation(citation)))
            text = event.payload.get("response_text")
            response_text = text if isinstance(text, str) else response_text
        items.append(
            ("done", {"status": "completed", "response_text": response_text, "replayed": True})
        )
    else:
        done: JsonObject = {"status": turn.status, "replayed": True}
        if turn.error_code is not None:
            done["error"] = {"code": turn.error_code, "message": "The turn could not be completed."}
        items.append(("done", done))
    return [TurnEvent(index, kind, data) for index, (kind, data) in enumerate(items, start=1)]


def _citation(citation: Citation) -> JsonObject:
    return {
        "code": citation_code(citation.ref),
        "source": citation.source.value,
        "ref": citation.ref,
        "locator": citation.locator,
        "quote": citation.quote,
    }


def _after_seq(header: str | None, query: int | None) -> int:
    if query is not None:
        return query
    if header is not None and header.strip().isdigit():
        return int(header.strip())
    return 0


@router.get(
    "/{turn_id}/stream",
    summary="Server-sent events for a turn",
    response_class=EventSourceResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def stream_turn(
    turn_id: TurnIdPath,
    principal: StreamPrincipal,
    runtime: RuntimeDep,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID", max_length=20)] = None,
    after: Annotated[int | None, Query(ge=0, description="Resume after this event id")] = None,
) -> EventSourceResponse:
    turn = await accessible_turn(runtime, principal, turn_id)
    after_seq = _after_seq(last_event_id, after)
    live = runtime.turns.broker.get(turn.turn_id)

    async def events() -> AsyncIterator[ServerSentEvent]:
        if live is not None:
            async for event in live.subscribe(after_seq):
                yield _sse(event)
            return
        for event in await _replay(runtime, turn):
            if event.seq > after_seq:
                yield _sse(event)

    return EventSourceResponse(
        events(),
        ping=runtime.settings.sse_ping_seconds,
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
