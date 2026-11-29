"""Persist Phase 2 worker, citation, HITL, and run-completion events.

Spec: .kiro/specs/outer-graph/requirements.md, section 5, and memory-tiers/requirements.md.
The event log remains the source of truth; the node does not write derived state directly because
Phase 1's MemoryBackend journals derived mutations atomically.
"""

from __future__ import annotations

from typing import cast

from kinship.skeleton.contracts import (
    AuditTrail,
    Event,
    EventSource,
    EventSourceKind,
)
from kinship.skeleton.nodes.common import GraphConfig, KinshipState, execute_node
from kinship.skeleton.types import JsonObject


def _json(value: object) -> JsonObject:
    return cast("JsonObject", value)


async def memory_writer(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Append accepted worker results and one complete audited turn event."""
    subject_id = state.get("subject_id")
    run_id = state.get("run_id")
    if subject_id is None or run_id is None:
        raise ValueError("router must run before memory_writer")

    async def work() -> dict[str, object]:
        now = config.clock.now()
        for result in state.get("worker_results", {}).values():
            citations = tuple(citation for claim in result.claims for citation in claim.citations)
            await config.memory.append_event(
                Event(
                    subject_id=subject_id,
                    event_type="worker_result_accepted",
                    timestamp=now,
                    payload=_json({"result": result.model_dump(mode="json")}),
                    source=EventSource(kind=EventSourceKind.WORKER, name=result.worker),
                    audit=result.audit,
                    citations=citations,
                    correlation_id=run_id,
                )
            )
        decision = state.get("escalation")
        if decision is not None:
            await config.memory.append_event(
                Event(
                    subject_id=subject_id,
                    event_type="escalation_decided",
                    timestamp=now,
                    payload={"decision": decision.model_dump(mode="json")},
                    source=EventSource(kind=EventSourceKind.SYSTEM, name="escalation_handler"),
                    audit=AuditTrail.instant(now, node="escalation_handler", run_id=run_id),
                    citations=tuple(decision.rationale[0].citations),
                    correlation_id=run_id,
                )
            )
        await config.memory.append_event(
            Event(
                subject_id=subject_id,
                event_type="run_completed",
                timestamp=now,
                payload=_json(
                    {
                        "run_id": str(run_id),
                        "intent": state.get("intent", "plan"),
                        "response_text": state.get("response_text", ""),
                        "citations": [
                            citation.model_dump(mode="json")
                            for citation in state.get("citations", [])
                        ],
                        "deliveries": [
                            delivery.model_dump(mode="json")
                            for delivery in state.get("deliveries", [])
                        ],
                        "hitl_decisions": [
                            decision.model_dump(mode="json")
                            for decision in state.get("hitl_decisions", [])
                        ],
                        "audit_spans": [
                            span.model_dump(mode="json") for span in state.get("audit_spans", [])
                        ],
                    }
                ),
                source=EventSource(kind=EventSourceKind.SYSTEM, name="memory_writer"),
                audit=AuditTrail.instant(now, node="outer_graph", run_id=run_id),
                citations=tuple(state.get("citations", [])),
                correlation_id=run_id,
            )
        )
        return {}

    return await execute_node("memory_writer", state, config.clock, work, tracer=config.tracer)
