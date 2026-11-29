"""Normalize and persist inbound stimuli before routing to subject loading.

Spec: .kiro/specs/outer-graph/requirements.md, sections 3, 4, and 5.
"""

from __future__ import annotations

from kinship.skeleton.contracts import AuditTrail, Event
from kinship.skeleton.nodes.common import (
    GraphConfig,
    KinshipState,
    execute_node,
    turn_state_reset,
)
from kinship.skeleton.types import EventId, new_run_id


async def inbound_event_router(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Persist an idempotent inbound event and attach graph identity fields."""
    event = state.get("inbound")
    if event is None:
        raise ValueError("graph input must contain an inbound event")
    inbound = event
    run_id = state.get("run_id") or new_run_id()

    async def work() -> dict[str, object]:
        existing: EventId | None = None
        prior = await config.memory.get_events(
            inbound.subject_id,
            event_types=[inbound.event_type],
            limit=500,
        )
        for candidate in reversed(prior):
            if candidate.payload.get("idempotency_key") == inbound.idempotency_key:
                existing = candidate.event_id
                break
        if existing is None:
            now = config.clock.now()
            source_event = Event(
                subject_id=inbound.subject_id,
                event_type=inbound.event_type,
                timestamp=inbound.received_at,
                payload=inbound.model_dump(mode="json"),
                source=inbound.actor,
                audit=AuditTrail.instant(now, node="inbound_event_router", run_id=run_id),
                correlation_id=run_id,
            )
            existing = await config.memory.append_event(source_event)
        return {
            **turn_state_reset(),
            "run_id": run_id,
            "app_id": config.app_id,
            "subject_id": inbound.subject_id,
            "inbound": inbound,
            "inbound_event_id": existing,
        }

    return await execute_node(
        "inbound_event_router", state, config.clock, work, tracer=config.tracer
    )
