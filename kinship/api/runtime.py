"""API runtime: per-turn graphs, the turn event broker, and the turn manager.

Spec: .kiro/specs/api-backend/design.md, sections 5 to 7.

* A turn is one graph run; ``turn_id`` is the graph ``run_id``. The LangGraph thread is the
  subject (``thread_config``), so at most one turn per subject is active at a time.
* Each turn gets a freshly built graph with fresh worker and verifier instances, because verifiers
  hold per-run state (``bind_prior_defects``). Memory, tools, the model, and the checkpointer are
  shared.
* Turns run as background tasks. Their ``astream_events(version="v2")`` output is translated into
  the public SSE vocabulary and appended to a per-turn buffer that any number of subscribers read,
  with ``Last-Event-ID`` resume. ``done`` closes a run segment: ``paused`` when a HITL interrupt is
  pending, ``completed`` or ``failed`` when the turn is terminal.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command, Interrupt, Overwrite
from pydantic import SecretStr

from kinship.api.store import ApiStore, TurnInProgressError, TurnOrigin, TurnRecord, TurnStatus
from kinship.apps.a_family_caregiver.config import AppConfigA
from kinship.apps.b_post_discharge.config import AppConfigB
from kinship.log import get_logger
from kinship.skeleton.channels.sms import SMSChannel
from kinship.skeleton.channels.ussd import USSDChannel
from kinship.skeleton.channels.web import WebChannel
from kinship.skeleton.channels.whatsapp import WhatsAppChannel
from kinship.skeleton.contracts import (
    AuditTrail,
    Channel,
    Citation,
    Event,
    EventSource,
    EventSourceKind,
    InboundEvent,
    MemoryBackend,
    Token,
    ToolRegistry,
    Verifier,
    Worker,
)
from kinship.skeleton.errors import ConfigurationError
from kinship.skeleton.graph import build_graph, thread_config
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.memory.working_memory import AuditSpan
from kinship.skeleton.nodes.citation_builder import citation_code
from kinship.skeleton.nodes.common import PROGRESS_EVENT_PREFIX, GraphConfig, PlanRouter
from kinship.skeleton.observability import sentry
from kinship.skeleton.observability.langfuse import GraphTracer, NoopTracer
from kinship.skeleton.observability.metrics import KinshipMetrics
from kinship.skeleton.policies.escalation import EscalationPolicy
from kinship.skeleton.tools.traced import TracedToolRegistry
from kinship.skeleton.types import Clock, JsonObject, RunId, new_run_id

log = get_logger(__name__)

APP_IDS: Mapping[str, str] = {"a": "a_family_caregiver", "b": "b_post_discharge"}
ChannelName = Literal["web", "sms", "whatsapp", "ussd"]
TurnEventType = Literal[
    "token",
    "tool_call",
    "worker_start",
    "worker_end",
    "verification",
    "citation",
    "hitl_pause",
    "hitl_resume",
    "audit",
    "done",
]
GRAPH_NODES = frozenset(
    {
        "inbound_event_router",
        "subject_loader",
        "intent_classifier",
        "planner",
        "executor",
        "reflector",
        "escalation_handler",
        "aggregator",
        "citation_builder",
        "hitl_gate",
        "channel_adapter",
        "pause",
        "audit_emitter",
        "memory_writer",
    }
)
FAILED_MESSAGE = "The turn could not be completed."


EMPTY: Mapping[str, object] = {}


def _unwrap(value: object) -> object:
    """Node outputs may wrap a reset value in LangGraph's ``Overwrite``."""
    return value.value if isinstance(value, Overwrite) else value


def _mapping(value: object) -> Mapping[str, object]:
    """Narrow an untyped LangGraph value to a string-keyed mapping (empty when it is not one)."""
    return cast("Mapping[str, object]", value) if isinstance(value, Mapping) else EMPTY


# ---------------------------------------------------------------------- events and broker
@dataclass(frozen=True, slots=True)
class TurnEvent:
    seq: int
    type: TurnEventType
    data: JsonObject


@dataclass(slots=True)
class TurnStream:
    """Append-only event buffer for one turn with condition-based fan-out."""

    turn_id: RunId
    max_events: int
    events: list[TurnEvent] = field(default_factory=list[TurnEvent])
    next_seq: int = 1
    open: bool = True
    final: bool = False
    last_done: JsonObject | None = None
    closed_at: float | None = None
    condition: asyncio.Condition = field(default_factory=asyncio.Condition)

    async def publish(self, event_type: TurnEventType, data: JsonObject) -> None:
        async with self.condition:
            self.events.append(TurnEvent(self.next_seq, event_type, data))
            self.next_seq += 1
            if len(self.events) > self.max_events:
                del self.events[: len(self.events) - self.max_events]
            if event_type == "done":
                self.open = False
                self.last_done = data
                self.final = data.get("status") in {"completed", "failed"}
                self.closed_at = asyncio.get_running_loop().time()
            self.condition.notify_all()

    async def reopen(self) -> None:
        async with self.condition:
            self.open = True
            self.closed_at = None
            self.condition.notify_all()

    async def subscribe(self, after_seq: int = 0) -> AsyncIterator[TurnEvent]:
        """Yield events after ``after_seq`` until the current run segment's ``done``."""
        cursor = after_seq
        while True:
            async with self.condition:
                pending = [event for event in self.events if event.seq > cursor]
                if not pending:
                    if not self.open:
                        return
                    await self.condition.wait()
                    continue
            for event in pending:
                cursor = event.seq
                yield event
                if event.type == "done":
                    return

    async def wait_closed(self) -> JsonObject | None:
        async with self.condition:
            await self.condition.wait_for(lambda: not self.open)
            return self.last_done


class TurnBroker:
    """Holds live and recently finished turn streams in this process."""

    def __init__(self, *, max_events: int, retention_seconds: float) -> None:
        self._streams: dict[RunId, TurnStream] = {}
        self._max_events = max_events
        self._retention = retention_seconds

    def open(self, turn_id: RunId) -> TurnStream:
        self._evict()
        stream = self._streams.get(turn_id)
        if stream is None:
            stream = TurnStream(turn_id=turn_id, max_events=self._max_events)
            self._streams[turn_id] = stream
        return stream

    def get(self, turn_id: RunId) -> TurnStream | None:
        self._evict()
        return self._streams.get(turn_id)

    def _evict(self) -> None:
        now = asyncio.get_running_loop().time()
        expired = [
            turn_id
            for turn_id, stream in self._streams.items()
            if stream.final
            and stream.closed_at is not None
            and now - stream.closed_at > self._retention
        ]
        for turn_id in expired:
            del self._streams[turn_id]


# ---------------------------------------------------------------------- graphs
@dataclass(frozen=True, slots=True)
class Roster:
    workers: Mapping[str, Worker]
    verifiers: Mapping[str, Verifier]
    router: PlanRouter | None = None


def default_roster(app_id: str) -> Roster:
    """Fresh worker and verifier instances for one turn."""
    if app_id == APP_IDS["a"]:
        config_a = AppConfigA()
        return Roster(config_a.worker_map, config_a.verifier_map, config_a.router)
    if app_id == APP_IDS["b"]:
        config_b = AppConfigB()
        return Roster(config_b.worker_map, config_b.verifier_map, config_b.router)
    raise ConfigurationError(f"unknown app {app_id!r}")


def make_channel(
    name: ChannelName, sink: Callable[[Token], Any] | None
) -> WebChannel | SMSChannel | WhatsAppChannel | USSDChannel:
    if name == "web":
        return WebChannel(sink=sink)
    if name == "sms":
        return SMSChannel()
    if name == "whatsapp":
        return WhatsAppChannel()
    return USSDChannel()


def make_llm(
    *,
    env: str,
    anthropic_key: str | None,
    anthropic_model: str,
    openai_key: str | None,
    openai_model: str,
) -> BaseChatModel:
    """Claude when its key is set, else GPT-4o; dev and test fall back to a deterministic stub.

    The only model call on the outer graph is the intent classifier, which already degrades to
    ``plan`` on provider errors, so no cross-provider retry wrapper is added here.
    """
    if anthropic_key:
        from langchain_anthropic import ChatAnthropic  # noqa: PLC0415 - optional provider import

        return ChatAnthropic(
            model_name=anthropic_model,
            api_key=SecretStr(anthropic_key),
            timeout=30.0,
            stop=None,
        )
    if openai_key:
        from langchain_openai import ChatOpenAI  # noqa: PLC0415 - optional provider import

        return ChatOpenAI(model=openai_model, api_key=SecretStr(openai_key), timeout=30.0)
    if env == "prod":
        raise ConfigurationError("prod requires ANTHROPIC_API_KEY or OPENAI_API_KEY")
    log.warning("llm_unconfigured_using_stub", env=env)
    return FakeListChatModel(responses=["plan"])


# ---------------------------------------------------------------------- turn manager
@dataclass(frozen=True, slots=True)
class TurnStart:
    turn: TurnRecord | None
    created: bool
    deferred: bool


@dataclass(frozen=True, slots=True)
class PendingDecision:
    decision_id: str
    payload: JsonObject


@dataclass(frozen=True, slots=True)
class TurnOutcome:
    status: str
    response_text: str


class TurnManager:
    """Starts, drives, pauses, resumes, and streams turns."""

    def __init__(
        self,
        *,
        store: ApiStore,
        memory: MemoryBackend,
        tools: ToolRegistry,
        llm: BaseChatModel,
        clock: Clock,
        checkpointer: object,
        broker: TurnBroker,
        roster: Callable[[str], Roster] = default_roster,
        knowledge: KBLoader | None = None,
        require_hitl: bool = False,
        tracer: GraphTracer | None = None,
        metrics: KinshipMetrics | None = None,
    ) -> None:
        self.store = store
        self.memory = memory
        self.tools = tools
        self.llm = llm
        self.clock = clock
        self.checkpointer = checkpointer
        self.broker = broker
        self._roster = roster
        self._knowledge = knowledge or KBLoader()
        self._require_hitl = require_hitl
        self.tracer: GraphTracer = tracer or NoopTracer()
        self.metrics = metrics or KinshipMetrics()
        self._tasks: dict[RunId, asyncio.Task[None]] = {}

    @property
    def knowledge(self) -> KBLoader:
        return self._knowledge

    # -------------------------------------------------------------- graph construction
    def graph(self, app_id: str, channel: Channel) -> Any:  # noqa: ANN401 - CompiledGraph is untyped
        roster = self._roster(app_id)
        return build_graph(
            GraphConfig(
                app_id=app_id,
                memory=self.memory,
                workers=roster.workers,
                verifiers=roster.verifiers,
                tools=TracedToolRegistry(self.tools, self.tracer),
                channel=channel,
                llm=self.llm,
                clock=self.clock,
                checkpointer=self.checkpointer,
                knowledge=self._knowledge,
                escalation_policy=EscalationPolicy(app_id),
                require_hitl=self._require_hitl,
                router=roster.router,
                tracer=self.tracer,
            )
        )

    def _channel_for(self, turn: TurnRecord, stream: TurnStream) -> Channel:
        async def sink(token: Token) -> None:
            data: JsonObject = {"kind": token.kind.value, "text": token.text}
            if token.claim_id is not None:
                data["claim_id"] = str(token.claim_id)
            if token.citation is not None:
                data["citation_ref"] = token.citation.ref
            await stream.publish("token", data)

        return make_channel(cast("ChannelName", turn.channel), sink)

    # -------------------------------------------------------------- start and resume
    async def start(
        self,
        *,
        inbound: InboundEvent,
        channel: ChannelName,
        origin: TurnOrigin,
        user_sub: str | None,
        idempotency_key: str | None,
        defer_if_busy: bool,
    ) -> TurnStart:
        """Create and launch a turn. A busy subject raises, or records the stimulus if deferring."""
        try:
            turn, created = await self.store.create_turn(
                turn_id=new_run_id(),
                subject_id=inbound.subject_id,
                app_id=inbound.app_id,
                user_sub=user_sub,
                channel=channel,
                origin=origin,
                idempotency_key=idempotency_key,
            )
        except TurnInProgressError:
            if not defer_if_busy:
                raise
            await self._record_deferred(inbound)
            return TurnStart(turn=None, created=False, deferred=True)
        if created:
            self.metrics.turn_started(turn.app_id, origin, channel)
            self.broker.open(turn.turn_id)
            self._launch(turn, {"inbound": inbound, "run_id": turn.turn_id})
            log.info(
                "turn_started",
                run_id=str(turn.turn_id),
                subject_id=str(turn.subject_id),
                app_id=turn.app_id,
                origin=origin,
                channel=channel,
            )
        return TurnStart(turn=turn, created=created, deferred=False)

    async def pending_decisions(self, turn: TurnRecord) -> list[PendingDecision]:
        """HITL interrupts on the subject's thread that belong to this turn."""
        graph = self.graph(turn.app_id, make_channel(cast("ChannelName", turn.channel), None))
        snapshot = await graph.aget_state(cast("RunnableConfig", thread_config(turn.subject_id)))
        interrupts = cast("Sequence[Interrupt]", snapshot.interrupts)
        pending: list[PendingDecision] = []
        for item in interrupts:
            value: object = item.value
            if isinstance(value, dict):
                payload = cast("JsonObject", value)
                if payload.get("run_id") == str(turn.turn_id):
                    pending.append(PendingDecision(decision_id=item.id, payload=payload))
        return pending

    async def resume(
        self,
        turn: TurnRecord,
        decision: PendingDecision,
        *,
        option: str,
        decided_by: str,
        reason: str | None,
    ) -> None:
        """Record the decision and continue the paused run. The caller has claimed the decision."""
        now = self.clock.now()
        await self.memory.append_event(
            Event(
                subject_id=turn.subject_id,
                event_type="hitl_resolved",
                timestamp=now,
                payload={
                    "turn_id": str(turn.turn_id),
                    "decision_id": decision.decision_id,
                    "request_id": str(decision.payload.get("request_id", "")),
                    "option": option,
                    "decided_by": decided_by,
                },
                source=EventSource(kind=EventSourceKind.USER, name=decided_by),
                audit=AuditTrail.instant(now, node="api.hitl", run_id=turn.turn_id),
                correlation_id=turn.turn_id,
            )
        )
        stream = self.broker.open(turn.turn_id)
        await stream.reopen()
        await stream.publish(
            "hitl_resume",
            {"decision_id": decision.decision_id, "option": option, "decided_by": decided_by},
        )
        value: JsonObject = {"option": option, "decided_by": decided_by}
        if reason is not None:
            value["reason"] = reason
        self._launch(turn, Command(resume={decision.decision_id: value}))
        log.info(
            "hitl_resolved",
            run_id=str(turn.turn_id),
            subject_id=str(turn.subject_id),
            option=option,
        )

    def _launch(self, turn: TurnRecord, graph_input: object) -> None:
        task = asyncio.create_task(self._drive(turn, graph_input), name=f"turn:{turn.turn_id}")
        self._tasks[turn.turn_id] = task
        task.add_done_callback(lambda _: self._tasks.pop(turn.turn_id, None))

    # -------------------------------------------------------------- driving a run
    async def _drive(self, turn: TurnRecord, graph_input: object) -> None:
        """Run one segment inside a Langfuse turn trace and a Sentry scope with turn ids."""
        resumed = isinstance(graph_input, Command)
        ids = {
            "subject_id": str(turn.subject_id),
            "turn_id": str(turn.turn_id),
            "user_id": turn.user_sub,
            "app_id": turn.app_id,
        }
        started = asyncio.get_running_loop().time()
        self.metrics.turns_running.inc()
        try:
            with (
                sentry.turn_scope(**ids),
                self.tracer.turn(
                    f"turn.{turn.app_id}",
                    user_id=turn.user_sub,
                    session_id=str(turn.subject_id),
                    metadata={
                        **ids,
                        "channel": turn.channel,
                        "origin": turn.origin,
                        "resumed": resumed,
                    },
                    tags=(turn.app_id, turn.origin, turn.channel),
                ) as observation,
            ):
                status = await self._run_segment(turn, graph_input, ids)
                observation.set(status=status)
        finally:
            self.metrics.turns_running.dec()
        self.metrics.turn_segment_ended(
            turn.app_id, status, asyncio.get_running_loop().time() - started
        )

    async def _run_segment(
        self, turn: TurnRecord, graph_input: object, ids: Mapping[str, str | None]
    ) -> str:
        stream = self.broker.open(turn.turn_id)
        config = cast("RunnableConfig", thread_config(turn.subject_id))
        try:
            await self.store.set_turn_status(turn.turn_id, "running")
            channel = self._channel_for(turn, stream)
            graph = self.graph(turn.app_id, channel)
            events = cast(
                "AsyncIterator[dict[str, object]]",
                graph.astream_events(graph_input, config=config, version="v2"),
            )
            async for event in events:
                await self._translate(stream, event, turn.app_id)
            snapshot = await graph.aget_state(config)
            return await self._finish(turn, stream, snapshot)
        except asyncio.CancelledError:
            await self._fail(turn, stream, "turn_cancelled")
            raise
        except Exception as exc:
            log.exception("turn_failed", run_id=str(turn.turn_id), subject_id=str(turn.subject_id))
            sentry.capture(exc, **ids)
            await self._fail(turn, stream, "turn_failed")
            return "failed"

    async def _finish(self, turn: TurnRecord, stream: TurnStream, snapshot: Any) -> str:  # noqa: ANN401 - StateSnapshot
        interrupts = cast("Sequence[Interrupt]", snapshot.interrupts)
        mine = [
            item for item in interrupts if _mapping(item.value).get("run_id") == str(turn.turn_id)
        ]
        if mine:
            item = mine[0]
            payload = cast("JsonObject", item.value)
            await self._record_hitl_request(turn, item.id, payload)
            await self.store.set_turn_status(turn.turn_id, "paused", pending_decision_id=item.id)
            await stream.publish(
                "hitl_pause",
                {
                    "decision_id": item.id,
                    "kind": str(payload.get("kind", "")),
                    "request_id": str(payload.get("request_id", "")),
                    "options": payload.get("options", []),
                    "summary": str(payload.get("summary", "")),
                    "evidence": payload.get("evidence", []),
                },
            )
            await stream.publish("done", {"status": "paused", "decision_id": item.id})
            self.metrics.hitl_paused(turn.app_id, str(payload.get("kind", "")))
            log.info("turn_paused", run_id=str(turn.turn_id), subject_id=str(turn.subject_id))
            return "paused"
        values = cast("Mapping[str, object]", snapshot.values)
        response_text = values.get("response_text", "")
        await self._set_terminal(turn, "completed", None)
        await stream.publish(
            "done",
            {
                "status": "completed",
                "response_text": response_text if isinstance(response_text, str) else "",
            },
        )
        log.info("turn_completed", run_id=str(turn.turn_id), subject_id=str(turn.subject_id))
        return "completed"

    async def _fail(self, turn: TurnRecord, stream: TurnStream, code: str) -> None:
        await self._set_terminal(turn, "failed", code)
        await stream.publish(
            "done", {"status": "failed", "error": {"code": code, "message": FAILED_MESSAGE}}
        )

    async def _set_terminal(self, turn: TurnRecord, status: TurnStatus, code: str | None) -> None:
        try:
            await self.store.set_turn_status(turn.turn_id, status, error_code=code)
        except Exception:
            log.exception("turn_status_write_failed", run_id=str(turn.turn_id))

    async def _translate(self, stream: TurnStream, event: Mapping[str, object], app: str) -> None:
        kind = event.get("event")
        name = str(event.get("name", ""))
        raw_data = event.get("data")
        data = _mapping(raw_data)
        if kind == "on_custom_event" and name.startswith(PROGRESS_EVENT_PREFIX):
            await self._translate_progress(
                stream, name.removeprefix(PROGRESS_EVENT_PREFIX), data, app
            )
            return
        raw_metadata = event.get("metadata")
        metadata = _mapping(raw_metadata)
        if (
            kind != "on_chain_end"
            or name not in GRAPH_NODES
            or metadata.get("langgraph_node") != name
        ):
            return
        raw_output = data.get("output")
        output = _mapping(raw_output)
        spans = _unwrap(output.get("audit_spans"))
        for span in cast("Sequence[object]", spans) if isinstance(spans, list) else ():
            if isinstance(span, AuditSpan):
                await stream.publish(
                    "audit",
                    {
                        "node": span.node,
                        "status": span.status,
                        "span_id": span.span_id,
                        "finished_at": span.finished_at.isoformat(),
                    },
                )
        citations = _unwrap(output.get("citations"))
        if name == "citation_builder" and isinstance(citations, list):
            for citation in cast("Sequence[object]", citations):
                if isinstance(citation, Citation):
                    await stream.publish(
                        "citation",
                        {
                            "code": citation_code(citation.ref),
                            "source": citation.source.value,
                            "ref": citation.ref,
                            "locator": citation.locator,
                            "quote": citation.quote,
                        },
                    )

    async def _translate_progress(
        self, stream: TurnStream, progress: str, data: Mapping[str, object], app: str
    ) -> None:
        payload = cast("JsonObject", dict(data))
        if progress == "worker_start":
            await stream.publish("worker_start", payload)
        elif progress == "citation_coverage":
            claims, rendered = payload.get("claims"), payload.get("rendered")
            if isinstance(claims, int) and isinstance(rendered, int):
                self.metrics.citations_checked(app, claims, rendered)
        elif progress == "worker_end":
            self.metrics.worker_ended(app, str(payload.get("worker")), str(payload.get("status")))
            calls = payload.pop("tool_calls", [])
            for call in cast("list[JsonObject]", calls) if isinstance(calls, list) else []:
                await stream.publish("tool_call", {**call, "worker": payload.get("worker")})
            await stream.publish("worker_end", payload)
        elif progress == "verification":
            self.metrics.verified(app, str(payload.get("worker")), str(payload.get("verdict")))
            await stream.publish("verification", payload)

    # -------------------------------------------------------------- audit events
    async def _record_hitl_request(
        self, turn: TurnRecord, decision_id: str, payload: JsonObject
    ) -> None:
        now = self.clock.now()
        evidence = payload.get("evidence")
        citations: list[Citation] = []
        for item in cast("list[object]", evidence) if isinstance(evidence, list) else []:
            with contextlib.suppress(ValueError):
                citations.append(Citation.model_validate(item))
        await self.memory.append_event(
            Event(
                subject_id=turn.subject_id,
                event_type="hitl_requested",
                timestamp=now,
                payload={
                    "turn_id": str(turn.turn_id),
                    "decision_id": decision_id,
                    "request_id": str(payload.get("request_id", "")),
                    "kind": str(payload.get("kind", "")),
                    "options": payload.get("options", []),
                },
                source=EventSource(kind=EventSourceKind.SYSTEM, name="api.turns"),
                audit=AuditTrail.instant(now, node="hitl_gate", run_id=turn.turn_id),
                citations=tuple(citations),
                correlation_id=turn.turn_id,
            )
        )

    async def _record_deferred(self, inbound: InboundEvent) -> None:
        """Keep a stimulus that arrived while the subject was busy; the next turn loads it."""
        now = self.clock.now()
        prior = await self.memory.get_events(
            inbound.subject_id, event_types=[inbound.event_type], limit=500
        )
        if any(event.payload.get("idempotency_key") == inbound.idempotency_key for event in prior):
            return
        await self.memory.append_event(
            Event(
                subject_id=inbound.subject_id,
                event_type=inbound.event_type,
                timestamp=inbound.received_at,
                payload=inbound.model_dump(mode="json"),
                source=inbound.actor,
                audit=AuditTrail.instant(now, node="api.deferred"),
            )
        )
        log.info(
            "turn_deferred_subject_busy", subject_id=str(inbound.subject_id), app_id=inbound.app_id
        )

    # -------------------------------------------------------------- waiting and shutdown
    async def wait(self, turn_id: RunId, within_seconds: float) -> TurnOutcome | None:
        """Wait for the current run segment to close; None on timeout or unknown turn."""
        stream = self.broker.get(turn_id)
        if stream is None:
            return None
        try:
            done = await asyncio.wait_for(stream.wait_closed(), timeout=within_seconds)
        except TimeoutError:
            return None
        if done is None:
            return None
        text = done.get("response_text")
        return TurnOutcome(
            status=str(done.get("status", "")),
            response_text=text if isinstance(text, str) else "",
        )

    async def shutdown(self, grace_seconds: float) -> None:
        """Let running turns finish within the grace period, then cancel the rest."""
        tasks = list(self._tasks.values())
        if not tasks:
            return
        _, still_running = await asyncio.wait(tasks, timeout=grace_seconds)
        for task in still_running:
            task.cancel()
        if still_running:
            await asyncio.wait(still_running, timeout=5.0)
        log.info("turns_shutdown", cancelled=len(still_running))

    @property
    def running(self) -> int:
        return len(self._tasks)
