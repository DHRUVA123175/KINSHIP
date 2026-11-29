"""Turn routes: start a web turn for an App A or App B subject.

Spec: .kiro/specs/api-backend/requirements.md, section 3.3. The turn runs in the background and
the response returns ``turn_id`` (the graph run id) with links to its stream, HITL, and audit
routes. A repeated ``Idempotency-Key`` returns the original turn with 200. A subject with an active
(queued, running, or HITL-paused) turn returns 409, because the subject is the graph thread.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Response, status

from kinship.api.deps import RuntimeDep, SubjectIdPath, accessible_subject, user_rate_limit
from kinship.api.errors import conflict, not_found
from kinship.api.routes.audit import turn_out
from kinship.api.runtime import APP_IDS
from kinship.api.schemas import IDEMPOTENCY_PATTERN, TurnAcceptedOut, TurnIn, TurnListOut
from kinship.api.security import Principal
from kinship.api.store import TurnInProgressError, TurnRecord
from kinship.skeleton.contracts import EventSource, EventSourceKind, UserTurn

router = APIRouter(tags=["turns"])
TurnsPrincipal = Annotated[Principal, Depends(user_rate_limit("turns"))]
IdempotencyHeader = Annotated[
    str | None, Header(alias="Idempotency-Key", pattern=IDEMPOTENCY_PATTERN)
]


def accepted(turn: TurnRecord) -> TurnAcceptedOut:
    base = f"/v1/turns/{turn.turn_id}"
    return TurnAcceptedOut(
        turn_id=turn.turn_id,
        subject_id=turn.subject_id,
        app_id=turn.app_id,
        status=turn.status,
        stream_url=f"{base}/stream",
        hitl_url=f"{base}/hitl",
        audit_url=f"{base}/audit",
    )


async def _start_turn(
    *,
    app: Literal["a", "b"],
    subject_id: SubjectIdPath,
    body: TurnIn,
    principal: Principal,
    runtime: RuntimeDep,
    response: Response,
    idempotency_key: str | None,
) -> TurnAcceptedOut:
    subject = await accessible_subject(runtime, principal, subject_id)
    if subject.app_id != APP_IDS[app]:
        raise not_found("subject_not_found", "Subject not found.")
    now = runtime.clock.now()
    key = idempotency_key or f"api:{principal.sub}:{now.isoformat()}:{subject.subject_id}"
    inbound = UserTurn(
        app_id=subject.app_id,
        subject_id=subject.subject_id,
        received_at=now,
        idempotency_key=f"api:{key}",
        actor=EventSource(kind=EventSourceKind.USER, name=principal.sub),
        channel="web",
        text=body.text,
        attachment_kind=body.attachment_kind,
    )
    try:
        started = await runtime.turns.start(
            inbound=inbound,
            channel="web",
            origin="api",
            user_sub=principal.sub,
            idempotency_key=idempotency_key,
            defer_if_busy=False,
        )
    except TurnInProgressError as exc:
        raise conflict(
            "turn_in_progress",
            "This subject has a turn in progress. Resolve or wait for it first.",
        ) from exc
    if started.turn is None:  # defer_if_busy=False never defers
        raise conflict("turn_in_progress", "This subject has a turn in progress.")
    response.status_code = status.HTTP_202_ACCEPTED if started.created else status.HTTP_200_OK
    return accepted(started.turn)


@router.post(
    "/v1/apps/a/subjects/{subject_id}/turns",
    response_model=TurnAcceptedOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start an App A (family caregiver) turn",
)
async def start_turn_a(
    *,
    subject_id: SubjectIdPath,
    body: TurnIn,
    principal: TurnsPrincipal,
    runtime: RuntimeDep,
    response: Response,
    idempotency_key: IdempotencyHeader = None,
) -> TurnAcceptedOut:
    return await _start_turn(
        app="a",
        subject_id=subject_id,
        body=body,
        principal=principal,
        runtime=runtime,
        response=response,
        idempotency_key=idempotency_key,
    )


@router.post(
    "/v1/apps/b/subjects/{subject_id}/turns",
    response_model=TurnAcceptedOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start an App B (post-discharge, CHW web view) turn",
)
async def start_turn_b(
    *,
    subject_id: SubjectIdPath,
    body: TurnIn,
    principal: TurnsPrincipal,
    runtime: RuntimeDep,
    response: Response,
    idempotency_key: IdempotencyHeader = None,
) -> TurnAcceptedOut:
    return await _start_turn(
        app="b",
        subject_id=subject_id,
        body=body,
        principal=principal,
        runtime=runtime,
        response=response,
        idempotency_key=idempotency_key,
    )


@router.get(
    "/v1/subjects/{subject_id}/turns",
    response_model=TurnListOut,
    summary="A subject's turns, newest first",
)
async def list_turns(
    subject_id: SubjectIdPath,
    principal: Annotated[Principal, Depends(user_rate_limit("default"))],
    runtime: RuntimeDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> TurnListOut:
    subject = await accessible_subject(runtime, principal, subject_id)
    turns = await runtime.store.list_turns(subject.subject_id, limit=limit)
    return TurnListOut(items=[turn_out(turn) for turn in turns])
