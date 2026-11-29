"""Emit the outer-graph audit checkpoint after delivery.

Spec: .kiro/specs/outer-graph/requirements.md, section 5, and memory-tiers/requirements.md.
Node-level spans are accumulated in working memory; ``memory_writer`` persists the full turn trace
as an append-only event.
"""

from __future__ import annotations

from kinship.log import get_logger
from kinship.skeleton.nodes.common import GraphConfig, KinshipState, execute_node

log = get_logger(__name__)


async def audit_emitter(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Log the completed node/span count before the durable memory write."""

    async def work() -> dict[str, object]:
        spans = state.get("audit_spans", [])
        log.info(
            "audit_trace_emitted",
            node="audit_emitter",
            run_id=str(state.get("run_id", "unknown")),
            subject_id=str(state.get("subject_id", "unknown")),
            span_count=len(spans),
            delivery_count=len(state.get("deliveries", [])),
        )
        return {}

    return await execute_node("audit_emitter", state, config.clock, work, tracer=config.tracer)
