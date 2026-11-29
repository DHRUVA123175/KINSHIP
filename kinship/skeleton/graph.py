# pyright: reportMissingTypeStubs=false
"""Build the Phase 2 outer LangGraph execution spine.

# pyright: reportMissingTypeStubs=false

Spec: .kiro/specs/outer-graph/requirements.md. The graph is one shared topology for both apps;
workers, channels, tools, and memory implementations are injected through ``GraphConfig``.

The graph is checkpoint-compatible with ``AsyncSqliteSaver`` and ``AsyncPostgresSaver`` only.
Callers must set ``configurable.thread_id`` to the subject UUID; ``thread_config`` provides the
canonical configuration helper so subject isolation cannot silently drift.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Literal, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from kinship.skeleton.nodes.aggregator import aggregator
from kinship.skeleton.nodes.audit_emitter import audit_emitter
from kinship.skeleton.nodes.channel_adapter import channel_adapter
from kinship.skeleton.nodes.citation_builder import citation_builder
from kinship.skeleton.nodes.common import GraphConfig, Intent, KinshipState, execute_node
from kinship.skeleton.nodes.escalation_handler import escalation_handler
from kinship.skeleton.nodes.executor import executor
from kinship.skeleton.nodes.hitl_gate import hitl_gate
from kinship.skeleton.nodes.inbound_event_router import inbound_event_router
from kinship.skeleton.nodes.intent_classifier import intent_classifier
from kinship.skeleton.nodes.memory_writer import memory_writer
from kinship.skeleton.nodes.planner import planner
from kinship.skeleton.nodes.reflector import reflector_node
from kinship.skeleton.nodes.subject_loader import subject_loader
from kinship.skeleton.types import SubjectId

Node = Callable[[KinshipState, GraphConfig], Awaitable[dict[str, object]]]
type CompiledGraph = Any
HitlRoute = Literal["channel_adapter", "pause"]


def route_by_intent(state: KinshipState) -> Intent:
    """Route only over the closed intent vocabulary."""
    intent = state.get("intent")
    if intent not in {"plan", "reflect", "escalate"}:
        raise ValueError(f"invalid graph intent: {intent!r}")
    return intent


def route_after_reflector(
    state: KinshipState,
) -> Literal["aggregator", "planner", "escalation_handler"]:
    """Route a report to surface, action planning, or policy escalation."""
    route = state.get("drift_route") or "surface"
    if route not in {"surface", "act", "escalate"}:
        route = "surface"
    return cast(
        "Literal['aggregator', 'planner', 'escalation_handler']",
        {
            "surface": "aggregator",
            "act": "planner",
            "escalate": "escalation_handler",
        }[route],
    )


def route_after_executor(state: KinshipState) -> Literal["aggregator", "escalation_handler"]:
    """Route verified worker escalation signals through policy before aggregation."""
    return "escalation_handler" if state.get("escalation_signals") else "aggregator"


def route_after_hitl(state: KinshipState) -> HitlRoute:
    """Deliver only after approval; rejected output goes to the audited pause branch."""
    return "channel_adapter" if state.get("hitl_approved", False) else "pause"


def thread_config(subject_id: SubjectId) -> dict[str, dict[str, str]]:
    """Return the only supported thread configuration: one LangGraph thread per subject."""
    return {"configurable": {"thread_id": str(subject_id)}}


def _validate_checkpointer(checkpointer: object | None) -> None:
    """Reject the sync SQLite saver, whose implementation breaks async streaming."""
    if checkpointer is None:
        return
    class_name = type(checkpointer).__name__
    module = type(checkpointer).__module__
    if class_name in {"SqliteSaver", "PostgresSaver"} or (
        ("checkpoint.sqlite" in module or "checkpoint.postgres" in module) and "aio" not in module
    ):
        raise TypeError(
            "Phase 2 requires AsyncSqliteSaver or AsyncPostgresSaver, never a sync saver"
        )
    if not isinstance(checkpointer, BaseCheckpointSaver):
        # LangGraph accepts protocol-compatible savers, but a random object is almost certainly a
        # wiring error. The cast used by compile below is intentionally the only unchecked seam.
        raise TypeError(f"unsupported checkpointer type: {type(checkpointer).__name__}")


def _bind(
    node: Node, config: GraphConfig
) -> Callable[[KinshipState], Awaitable[dict[str, object]]]:
    """Close graph dependencies over a node without serializing them into state."""

    async def bound(state: KinshipState) -> dict[str, object]:
        return await node(state, config)

    return bound


async def _pause(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Record a rejected HITL result without delivering it."""

    async def work() -> dict[str, object]:
        return {"response_text": state.get("response_text", "") + " [delivery not approved]"}

    return await execute_node("pause", state, config.clock, work, tracer=config.tracer)


def build_graph(config: GraphConfig) -> CompiledGraph:
    """Assemble and compile the shared Phase 2 outer StateGraph.

    The returned graph supports ``ainvoke``, ``astream``, and
    ``astream_events(version="v2")``. When a checkpointer is supplied it must be an async saver;
    callers own its async context-manager lifetime.
    """
    _validate_checkpointer(config.checkpointer)
    builder: Any = StateGraph(KinshipState)
    nodes: Mapping[str, Node] = {
        "inbound_event_router": inbound_event_router,
        "subject_loader": subject_loader,
        "intent_classifier": intent_classifier,
        "planner": planner,
        "executor": executor,
        "reflector": reflector_node,
        "escalation_handler": escalation_handler,
        "aggregator": aggregator,
        "citation_builder": citation_builder,
        "hitl_gate": hitl_gate,
        "channel_adapter": channel_adapter,
        "pause": _pause,
        "audit_emitter": audit_emitter,
        "memory_writer": memory_writer,
    }
    for name, node in nodes.items():
        builder.add_node(name, _bind(node, config))

    builder.add_edge(START, "inbound_event_router")
    builder.add_edge("inbound_event_router", "subject_loader")
    builder.add_edge("subject_loader", "intent_classifier")
    builder.add_conditional_edges(
        "intent_classifier",
        route_by_intent,
        {"plan": "planner", "reflect": "reflector", "escalate": "escalation_handler"},
    )
    builder.add_edge("planner", "executor")
    builder.add_conditional_edges(
        "executor",
        route_after_executor,
        {"aggregator": "aggregator", "escalation_handler": "escalation_handler"},
    )
    builder.add_conditional_edges(
        "reflector",
        route_after_reflector,
        {
            "aggregator": "aggregator",
            "planner": "planner",
            "escalation_handler": "escalation_handler",
        },
    )
    builder.add_edge("escalation_handler", "aggregator")
    builder.add_edge("aggregator", "citation_builder")
    builder.add_edge("citation_builder", "hitl_gate")
    builder.add_conditional_edges(
        "hitl_gate",
        route_after_hitl,
        {"channel_adapter": "channel_adapter", "pause": "pause"},
    )
    builder.add_edge("channel_adapter", "audit_emitter")
    builder.add_edge("pause", "audit_emitter")
    builder.add_edge("audit_emitter", "memory_writer")
    builder.add_edge("memory_writer", END)

    return builder.compile(checkpointer=config.checkpointer)
