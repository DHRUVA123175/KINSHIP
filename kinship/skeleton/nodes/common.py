"""Shared Phase 2 graph state, runtime dependencies, reducers, and node instrumentation.

Spec: .kiro/specs/outer-graph/requirements.md, sections 3 and 5. The graph keeps working
memory in LangGraph state; persistent facts go through ``MemoryBackend``.
"""

from __future__ import annotations

import operator
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Annotated, Literal, TypedDict, cast

from langchain_core.callbacks.manager import adispatch_custom_event
from langchain_core.language_models import BaseChatModel
from langgraph.types import Overwrite

from kinship.log import get_logger
from kinship.skeleton.contracts import (
    AppId,
    Channel,
    ChannelEvent,
    Citation,
    Claim,
    Clock,
    DeliveryReceipt,
    EscalationDecision,
    EscalationPolicy,
    EscalationSignal,
    InboundEvent,
    MemoryBackend,
    Plan,
    PlanStep,
    SubjectState,
    ToolRegistry,
    UserTurn,
    Verification,
    Verifier,
    Worker,
    WorkerResult,
)
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.memory.working_memory import AuditSpan, HitlDecision, merge_worker_results
from kinship.skeleton.observability.langfuse import GraphTracer, NoopTracer
from kinship.skeleton.types import EventId, RunId, SubjectId, UtcDatetime

log = get_logger(__name__)

Intent = Literal["plan", "reflect", "escalate"]


class KinshipState(TypedDict, total=False):
    """Working memory carried by the outer StateGraph."""

    run_id: RunId
    app_id: AppId
    subject_id: SubjectId
    inbound: InboundEvent
    inbound_event_id: EventId
    subject: SubjectState
    intent: Intent
    plan: Plan | None
    worker_results: Annotated[dict[str, WorkerResult], merge_worker_results]
    verifications: Annotated[list[Verification], operator.add]
    aggregated_output: tuple[Claim, ...] | None
    citations: Annotated[list[Citation], operator.add]
    deliveries: Annotated[list[DeliveryReceipt], operator.add]
    hitl_decisions: Annotated[list[HitlDecision], operator.add]
    audit_spans: Annotated[list[AuditSpan], operator.add]
    escalation: EscalationDecision | None
    escalation_signals: Annotated[list[EscalationSignal], operator.add]
    drift_report: object | None
    drift_route: Literal["surface", "act", "escalate"] | None
    hitl_required: bool
    hitl_approved: bool
    response_text: str
    error: str | None


def turn_state_reset() -> dict[str, object]:
    """Values that start every new run on a subject thread from a clean slate.

    The LangGraph thread is the subject, so checkpointed state persists across turns. Fields with
    reducers would otherwise accumulate (and ``merge_worker_results`` rejects a second turn whose
    step ids repeat), so they are replaced with ``Overwrite`` rather than merged.
    """
    return {
        "worker_results": Overwrite({}),
        "verifications": Overwrite([]),
        "citations": Overwrite([]),
        "deliveries": Overwrite([]),
        "hitl_decisions": Overwrite([]),
        "audit_spans": Overwrite([]),
        "escalation_signals": Overwrite([]),
        "plan": None,
        "aggregated_output": None,
        "escalation": None,
        "drift_report": None,
        "drift_route": None,
        "hitl_required": False,
        "hitl_approved": False,
        "response_text": "",
        "error": None,
    }


def _empty_verifiers() -> dict[str, Verifier]:
    return {}


@dataclass(frozen=True, slots=True)
class PlanRoute:
    """Steps an app router chose for one inbound event, with the reason."""

    steps: tuple[PlanStep, ...]
    rationale: str


PlanRouter = Callable[[InboundEvent, SubjectState, Mapping[str, Worker]], PlanRoute | None]


@dataclass(frozen=True, slots=True)
class GraphConfig:
    """Dependencies and policies captured by a compiled graph.

    The object is never placed in graph state or checkpoints. Nodes close over it when the graph
    is assembled, keeping database connections, model clients, and protocol implementations out
    of serialized working memory.
    """

    app_id: AppId
    memory: MemoryBackend
    workers: Mapping[str, Worker]
    tools: ToolRegistry
    channel: Channel
    llm: BaseChatModel
    clock: Clock
    checkpointer: object | None = None
    require_hitl: bool = False
    recent_events: int = 50
    recall_k: int = 8
    token_budget: int = 4000
    worker_timeout_seconds: float = 30.0
    verifiers: Mapping[str, Verifier] = field(default_factory=_empty_verifiers)
    knowledge: KBLoader | None = None
    escalation_policy: EscalationPolicy | None = None
    router: PlanRouter | None = None
    tracer: GraphTracer | None = None


@dataclass(frozen=True, slots=True)
class NodeRuntime:
    """Runtime dependencies passed to individual node functions."""

    config: GraphConfig


async def execute_node(
    name: str,
    state: KinshipState,
    clock: Clock,
    work: Callable[[], Awaitable[dict[str, object]]],
    *,
    tracer: GraphTracer | None = None,
) -> dict[str, object]:
    """Log a node's entry and exit and attach a checkpoint-safe audit span.

    ``work`` is an async zero-argument callable returning a partial state update. The helper is
    deliberately small so every node has identical structured logging and timing behaviour.
    """
    started = time.perf_counter()
    log.info(
        "node_entered",
        node=name,
        run_id=str(state.get("run_id", "unknown")),
        subject_id=str(state.get("subject_id", "unknown")),
        app_id=state.get("app_id", "unknown"),
    )
    span = (tracer or NoopTracer()).span(
        f"node.{name}",
        kind="chain",
        metadata={
            "node": name,
            "run_id": str(state.get("run_id", "unknown")),
            "subject_id": str(state.get("subject_id", "unknown")),
            "app_id": str(state.get("app_id", "unknown")),
        },
    )
    try:
        with span:
            update = await work()
    except Exception as exc:
        log.exception(
            "node_failed",
            node=name,
            run_id=str(state.get("run_id", "unknown")),
            subject_id=str(state.get("subject_id", "unknown")),
            error=type(exc).__name__,
        )
        raise
    timestamp = clock.now()
    span = AuditSpan(
        span_id=f"{name[:20]}-{time.time_ns() % 10**18:018d}",
        node=name,
        status="ok",
        started_at=timestamp,
        finished_at=timestamp,
    )
    result = dict(update)
    existing = result.get("audit_spans")
    # A node that resets turn state passes ``Overwrite``; keep the reset and add this span.
    result["audit_spans"] = (
        Overwrite([*cast("list[AuditSpan]", existing.value), span])
        if isinstance(existing, Overwrite)
        else [span]
    )
    log.info(
        "node_exited",
        node=name,
        run_id=str(state.get("run_id", "unknown")),
        subject_id=str(state.get("subject_id", "unknown")),
        duration_ms=round((time.perf_counter() - started) * 1000, 3),
    )
    return result


PROGRESS_EVENT_PREFIX = "kinship."
# A worker output key: when true, the turn pauses at the HITL gate before delivery.
REQUIRES_HITL = "requires_hitl"


async def emit_progress(name: str, data: Mapping[str, object]) -> None:
    """Publish a progress event visible to ``astream_events`` consumers as ``on_custom_event``.

    Spec: .kiro/specs/api-backend/design.md, section 6. The event name is prefixed with
    ``kinship.``. Data must hold ids, codes, and counts only, never PHI. Outside a LangGraph run
    (direct node unit tests) there is no parent run to attach to and the event is skipped.
    """
    try:
        await adispatch_custom_event(f"{PROGRESS_EVENT_PREFIX}{name}", dict(data))
    except RuntimeError:
        log.debug("progress_event_skipped", progress=name)


def text_from_event(event: InboundEvent) -> str:
    """Extract text used for episodic recall and deterministic routing."""
    if isinstance(event, (UserTurn, ChannelEvent)):
        return event.text or ""
    value = event.payload.get("text")
    return value if isinstance(value, str) else ""


def claim_citations(claims: Sequence[object]) -> list[Citation]:
    """Collect and deduplicate citations from Claim-shaped values."""
    result: list[Citation] = []
    seen: set[tuple[str, str, str | None]] = set()
    for claim in claims:
        citations = getattr(claim, "citations", ())
        for citation in citations:
            key = (citation.source.value, citation.ref, citation.locator)
            if key not in seen:
                seen.add(key)
                result.append(citation)
    return result


def deadline(config: GraphConfig) -> UtcDatetime:
    """Return a bounded worker deadline from the injected clock."""
    return config.clock.now() + timedelta(seconds=config.worker_timeout_seconds)
