"""Load one subject's separated memory tiers into working graph state.

Spec: .kiro/specs/outer-graph/requirements.md, sections 3 and 5; memory-tiers/requirements.md.
"""

from __future__ import annotations

from kinship.skeleton.nodes.common import GraphConfig, KinshipState, execute_node, text_from_event


async def subject_loader(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Load derived state, recent events, and subject-filtered episodic recall."""
    subject_id = state.get("subject_id")
    inbound = state.get("inbound")
    if subject_id is None or inbound is None:
        raise ValueError("inbound_event_router must run before subject_loader")

    async def work() -> dict[str, object]:
        subject = await config.memory.load_subject(
            subject_id,
            recent=config.recent_events,
            recall_query=text_from_event(inbound) or None,
        )
        return {"subject": subject}

    return await execute_node("subject_loader", state, config.clock, work, tracer=config.tracer)
