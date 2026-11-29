"""HITL routes: list a turn's pending decision and resolve it.

Spec: .kiro/specs/api-backend/requirements.md, section 3.5, and hitl-interrupts/requirements.md,
section 4. ``decision_id`` is the LangGraph interrupt id. Resolution is idempotent by decision: the
first valid resolution atomically claims it and a later one gets 409. The option must be one the
interrupt offered; there is no default, so a missing or unknown option is never approval.
``decided_by`` is the authenticated principal id.
"""

from __future__ import annotations

import contextlib
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Path, status

from kinship.api.deps import RuntimeDep, TurnIdPath, accessible_turn, user_rate_limit
from kinship.api.errors import ApiError, conflict, not_found
from kinship.api.runtime import PendingDecision
from kinship.api.schemas import HitlDecisionOut, HitlPendingOut, HitlResolvedOut, HitlResolveIn
from kinship.api.security import Principal
from kinship.skeleton.contracts import Citation

router = APIRouter(prefix="/v1/turns", tags=["hitl"])
HitlPrincipal = Annotated[Principal, Depends(user_rate_limit("hitl"))]
DecisionIdPath = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


def _options(decision: PendingDecision) -> list[str]:
    raw = decision.payload.get("options")
    values = cast("list[object]", raw) if isinstance(raw, list) else []
    return [value for value in values if isinstance(value, str)]


def _decision_out(decision: PendingDecision) -> HitlDecisionOut:
    raw = decision.payload.get("evidence")
    evidence: list[Citation] = []
    for item in cast("list[object]", raw) if isinstance(raw, list) else []:
        with contextlib.suppress(ValueError):
            evidence.append(Citation.model_validate(item))
    return HitlDecisionOut(
        decision_id=decision.decision_id,
        request_id=str(decision.payload.get("request_id", "")),
        kind=str(decision.payload.get("kind", "")),
        summary=str(decision.payload.get("summary", "")),
        options=_options(decision),
        evidence=evidence,
    )


@router.get("/{turn_id}/hitl", response_model=HitlPendingOut, summary="Pending HITL decisions")
async def get_hitl(
    turn_id: TurnIdPath, principal: HitlPrincipal, runtime: RuntimeDep
) -> HitlPendingOut:
    turn = await accessible_turn(runtime, principal, turn_id)
    pending = await runtime.turns.pending_decisions(turn) if turn.status == "paused" else []
    return HitlPendingOut(
        turn_id=turn.turn_id, status=turn.status, pending=[_decision_out(d) for d in pending]
    )


@router.post(
    "/{turn_id}/hitl/{decision_id}/resolve",
    response_model=HitlResolvedOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Resolve a pending HITL decision and resume the turn",
)
async def resolve_hitl(
    turn_id: TurnIdPath,
    decision_id: DecisionIdPath,
    body: HitlResolveIn,
    principal: HitlPrincipal,
    runtime: RuntimeDep,
) -> HitlResolvedOut:
    turn = await accessible_turn(runtime, principal, turn_id)
    if turn.status != "paused":
        raise conflict("decision_not_pending", "This turn has no pending decision.")
    if turn.pending_decision_id != decision_id:
        raise not_found("decision_not_found", "Decision not found.")
    pending = {d.decision_id: d for d in await runtime.turns.pending_decisions(turn)}
    decision = pending.get(decision_id)
    if decision is None:
        raise not_found("decision_not_found", "Decision not found.")
    if body.option not in _options(decision):
        raise ApiError(422, "invalid_option", "The option is not one this decision offers.")
    if not await runtime.store.claim_decision(turn.turn_id, decision_id):
        raise conflict("decision_not_pending", "This decision was already resolved.")
    await runtime.turns.resume(
        turn, decision, option=body.option, decided_by=principal.sub, reason=body.reason
    )
    return HitlResolvedOut(
        turn_id=turn.turn_id,
        decision_id=decision_id,
        option=body.option,
        status="running",
        stream_url=f"/v1/turns/{turn.turn_id}/stream",
    )
