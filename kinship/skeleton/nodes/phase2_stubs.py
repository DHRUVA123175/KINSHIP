"""Phase 2 placeholders for Phase 4 reflector and escalation branches.

They preserve the outer graph topology without implementing clinical drift detection or escalation
policy. Every placeholder claim is an observation about graph processing
and cites the inbound event.
"""

from __future__ import annotations

from kinship.skeleton.contracts import Citation, Claim, ClaimKind
from kinship.skeleton.nodes.common import GraphConfig, KinshipState, execute_node


def _inbound_citation(state: KinshipState, config: GraphConfig) -> Citation:
    subject = state.get("subject")
    if subject is None or not subject.recent_events:
        raise ValueError("subject_loader must provide a cited inbound event")
    return Citation.to_event(subject.recent_events[-1].event_id, at=config.clock.now())


async def reflector_stub(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Route scheduled wake-ups through a cited placeholder until Phase 4."""

    async def work() -> dict[str, object]:
        claim = Claim(
            kind=ClaimKind.OBSERVATION,
            text="The scheduled reflection reached the Phase 2 graph spine.",
            citations=(_inbound_citation(state, config),),
            confidence=1.0,
        )
        return {"aggregated_output": (claim,), "citations": list(claim.citations)}

    return await execute_node("reflector_stub", state, config.clock, work, tracer=config.tracer)


async def escalation_handler_stub(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Route high-acuity events through a cited placeholder until Phase 4 policy logic."""

    async def work() -> dict[str, object]:
        claim = Claim(
            kind=ClaimKind.OBSERVATION,
            text="A high-acuity inbound event reached the Phase 2 escalation branch.",
            citations=(_inbound_citation(state, config),),
            confidence=1.0,
        )
        return {"aggregated_output": (claim,), "citations": list(claim.citations)}

    return await execute_node(
        "escalation_handler_stub", state, config.clock, work, tracer=config.tracer
    )
