"""Handle worker and reflector escalation signals before the HITL gate.

Spec: .kiro/steering/escalation-policy.md and hitl-interrupts/requirements.md. The handler never
sends directly; it produces a cited decision and lets the existing HITL/channel spine continue.
"""

from __future__ import annotations

from kinship.skeleton.contracts import Claim, Incident
from kinship.skeleton.nodes.common import GraphConfig, KinshipState, execute_node
from kinship.skeleton.policies.escalation import EscalationPolicy


async def escalation_handler(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Evaluate current escalation signals with a monotonic policy."""
    subject = state.get("subject")
    signals = state.get("escalation_signals", [])
    if subject is None or not signals:
        return {"escalation": None}

    async def work() -> dict[str, object]:
        policy = config.escalation_policy or EscalationPolicy(config.app_id)
        incident = Incident(
            subject_id=subject.subject.subject_id,
            signals=tuple(signals),
            opened_at=config.clock.now(),
            run_id=state.get("run_id"),
        )
        decision = policy.decide(incident, subject)
        claims: list[Claim] = list(decision.rationale)
        if decision.user_safety_message is not None:
            claims.insert(0, decision.user_safety_message)
        return {
            "escalation": decision,
            "aggregated_output": tuple(claims),
            "citations": [citation for claim in claims for citation in claim.citations],
            "hitl_required": decision.requires_hitl,
        }

    return await execute_node("escalation_handler", state, config.clock, work, tracer=config.tracer)
