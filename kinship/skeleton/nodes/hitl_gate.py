"""Pause before delivery when the configured Phase 2 HITL gate requires approval.

Spec: .kiro/specs/hitl-interrupts/requirements.md, sections 1, 3, and 4. The interrupt is the
first side-effecting operation in the gate, so LangGraph can safely replay the node on resume.
"""

from __future__ import annotations

from typing import cast

from langgraph.types import interrupt

from kinship.log import get_logger
from kinship.skeleton.memory.working_memory import HitlDecision
from kinship.skeleton.nodes.common import GraphConfig, KinshipState
from kinship.skeleton.observability.langfuse import NoopTracer

log = get_logger(__name__)


async def hitl_gate(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Trace the gate; an interrupt is recorded as a pause, not an error."""
    tracer = config.tracer or NoopTracer()
    with tracer.span(
        "node.hitl_gate",
        kind="chain",
        metadata={
            "node": "hitl_gate",
            "run_id": str(state.get("run_id", "unknown")),
            "subject_id": str(state.get("subject_id", "unknown")),
            "app_id": config.app_id,
        },
    ):
        return await _hitl_gate(state, config)


async def _hitl_gate(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Interrupt for approval, then return a checkpoint-safe human decision."""
    run_id = state.get("run_id")
    subject_id = state.get("subject_id")
    if run_id is None or subject_id is None:
        raise ValueError("router must run before hitl_gate")
    log.info("node_entered", node="hitl_gate", run_id=str(run_id), subject_id=str(subject_id))
    decision = state.get("escalation")
    emergency = decision is not None and decision.level.value == "emergency"
    requires = (
        config.require_hitl
        or state.get("hitl_required", False)
        or state.get("intent") == "escalate"
    ) and not emergency
    if not requires:
        log.info("hitl_gate_skipped", run_id=str(run_id), subject_id=str(subject_id))
        log.info("node_exited", node="hitl_gate", run_id=str(run_id), subject_id=str(subject_id))
        return {"hitl_required": False, "hitl_approved": True}

    citations = tuple(state.get("citations", []))
    payload = {
        "request_id": f"{run_id}:output",
        "kind": "PlanApproval",
        "run_id": str(run_id),
        "subject_id": str(subject_id),
        "summary": state.get("response_text", "Approve the cited response before delivery."),
        "evidence": [citation.model_dump(mode="json") for citation in citations],
        "options": ["approve", "reject"],
    }
    decision_value = interrupt(payload)
    decision = cast("dict[str, object]", decision_value) if isinstance(decision_value, dict) else {}
    option = decision.get("option")
    approved = option == "approve"  # a missing or unknown option is never approval
    decided_by = decision.get("decided_by", "human")
    reason = decision.get("reason")
    hitl = HitlDecision(
        request_id=f"{run_id}:output",
        option="approve" if approved else "reject",
        decided_by=decided_by if isinstance(decided_by, str) else "human",
        reason=reason if isinstance(reason, str) else None,
        decided_at=config.clock.now(),
    )
    log.info(
        "hitl_resumed",
        run_id=str(run_id),
        subject_id=str(subject_id),
        approved=approved,
    )
    log.info(
        "node_exited",
        node="hitl_gate",
        run_id=str(run_id),
        subject_id=str(subject_id),
    )
    return {
        "hitl_approved": approved,
        "hitl_decisions": [hitl],
    }
