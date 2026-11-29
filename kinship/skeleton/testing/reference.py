"""Reference implementations: Clock, Worker, Verifier, Channel, ToolRegistry, EscalationPolicy.

See ``kinship.skeleton.testing`` for scope. The memory protocol's reference implementation is
the real one (``KinshipMemory`` on a temporary SQLite file and chromadb directory).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta

from kinship.skeleton.contracts import (
    ChannelName,
    Claim,
    ClaimKind,
    DeliveryReceipt,
    EscalationAction,
    EscalationDecision,
    EscalationLevel,
    EscalationTarget,
    InboundEvent,
    Incident,
    MCPServer,
    Recipient,
    SideEffect,
    SubjectState,
    Token,
    TokenKind,
    Tool,
    ToolCallRecord,
    ToolCallStatus,
    ToolRegistry,
    ToolSpec,
    Verification,
    WorkerContext,
    WorkerResult,
)
from kinship.skeleton.errors import (
    HitlApprovalMissingError,
    ToolNotFoundError,
    ToolNotPermittedError,
)
from kinship.skeleton.types import JsonObject, RunId, SubjectId, ToolCallId, new_tool_call_id


# =========================================================================== clock
class FixedClock:
    """A clock that only moves when told to."""

    def __init__(self, start: datetime | None = None) -> None:
        self._now = start or datetime(2026, 1, 5, 9, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> datetime:
        self._now += delta
        return self._now


# =========================================================================== worker / verifier
class ScriptedWorker:
    """Worker whose results come from a function of (ctx, state)."""

    def __init__(
        self,
        *,
        name: str,
        app_id: str,
        respond: Callable[[WorkerContext, SubjectState], WorkerResult],
        required_tools: Sequence[str] = (),
        version: str = "0.0.0",
        description: str = "Scripted reference worker.",
    ) -> None:
        self._name = name
        self._app_id = app_id
        self._respond = respond
        self._required_tools = tuple(required_tools)
        self._version = version
        self._description = description
        self.calls: list[tuple[str, int]] = []

    @property
    def name(self) -> str:
        return self._name

    @property
    def app_id(self) -> str:
        return self._app_id

    @property
    def version(self) -> str:
        return self._version

    @property
    def description(self) -> str:
        return self._description

    @property
    def required_tools(self) -> Sequence[str]:
        return self._required_tools

    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult:
        self.calls.append((ctx.step.step_id, ctx.attempt))
        return self._respond(ctx, state)


class ScriptedVerifier:
    """Verifier whose verdicts come from a function; fails closed if the function raises."""

    def __init__(
        self,
        *,
        name: str,
        target_worker: str,
        judge: Callable[[WorkerResult, SubjectState], Verification],
        max_retries: int = 2,
    ) -> None:
        self._name = name
        self._target = target_worker
        self._judge = judge
        self._max_retries = max_retries

    @property
    def name(self) -> str:
        return self._name

    @property
    def target_worker(self) -> str:
        return self._target

    @property
    def max_retries(self) -> int:
        return self._max_retries

    async def verify(self, result: WorkerResult, state: SubjectState) -> Verification:
        return self._judge(result, state)


# =========================================================================== channel
class QueueChannel:
    """Channel backed by an asyncio queue (inbound) and a transcript list (outbound).

    ``deliver`` stands in for a verified webhook. ``send`` buffers tokens, records the rendered
    text, and counts citation tokens so tests can assert none were dropped.
    """

    def __init__(self, channel_id: ChannelName = "web", *, streaming: bool = True) -> None:
        self._channel_id: ChannelName = channel_id
        self._streaming = streaming
        self._inbound: asyncio.Queue[InboundEvent] = asyncio.Queue()
        self.sent: list[tuple[Recipient, str, tuple[Token, ...]]] = []

    @property
    def channel_id(self) -> ChannelName:
        return self._channel_id

    @property
    def supports_streaming(self) -> bool:
        return self._streaming

    async def deliver(self, event: InboundEvent) -> None:
        await self._inbound.put(event)

    async def send(self, stream: AsyncIterator[Token], *, recipient: Recipient) -> DeliveryReceipt:
        tokens = [tok async for tok in stream]
        text = "".join(
            tok.text if tok.kind is not TokenKind.CITATION else f"[{tok.text}]"
            for tok in tokens
            if tok.kind in {TokenKind.TEXT, TokenKind.CITATION}
        )
        self.sent.append((recipient, text, tuple(tokens)))
        return DeliveryReceipt(
            channel=self._channel_id,
            provider_message_ids=(f"local-{len(self.sent)}",),
            delivered_at=datetime.now(UTC),
            segments=1,
            citations_rendered=sum(1 for t in tokens if t.kind is TokenKind.CITATION),
        )

    async def receive(self) -> InboundEvent:
        return await self._inbound.get()


# =========================================================================== tool registry
class InMemoryToolRegistry:
    """Registry over in-process async handlers, with scoping, idempotency, and HITL gating.

    Argument checking is limited to the schema's ``required`` keys; full JSON Schema
    validation belongs to the production registry (Phase 3).
    """

    def __init__(
        self,
        tools: Sequence[Tool],
        *,
        allowed: frozenset[str] | None = None,
        approved_hitl: set[str] | None = None,
        records: dict[ToolCallId, ToolCallRecord] | None = None,
        by_key: dict[str, ToolCallId] | None = None,
    ) -> None:
        self._tools = {t.spec.name: t for t in tools}
        self._allowed = allowed
        self.approved_hitl: set[str] = approved_hitl if approved_hitl is not None else set()
        self._records: dict[ToolCallId, ToolCallRecord] = records if records is not None else {}
        self._by_key: dict[str, ToolCallId] = by_key if by_key is not None else {}

    def _visible(self, name: str) -> bool:
        return self._allowed is None or name in self._allowed

    async def get_tool(self, name: str) -> Tool:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolNotFoundError(name)
        if not self._visible(name):
            raise ToolNotPermittedError(name)
        return tool

    async def list_tools(self) -> list[ToolSpec]:
        return [t.spec for n, t in sorted(self._tools.items()) if self._visible(n)]

    def scoped(self, allowed: Sequence[str]) -> ToolRegistry:
        narrowed = frozenset(allowed) if self._allowed is None else self._allowed & set(allowed)
        return InMemoryToolRegistry(
            list(self._tools.values()),
            allowed=narrowed,
            approved_hitl=self.approved_hitl,
            records=self._records,
            by_key=self._by_key,
        )

    async def call(
        self,
        name: str,
        arguments: JsonObject,
        *,
        run_id: RunId,
        subject_id: SubjectId,
        idempotency_key: str,
        hitl_request_id: str | None = None,
    ) -> ToolCallRecord:
        tool = await self.get_tool(name)
        if (existing := self._by_key.get(idempotency_key)) is not None:
            return self._records[existing]
        if tool.spec.side_effect is SideEffect.EXTERNAL_SEND and (
            hitl_request_id is None or hitl_request_id not in self.approved_hitl
        ):
            raise HitlApprovalMissingError(name)
        started = datetime.now(UTC)
        t0 = time.perf_counter()
        output = None
        error: str | None = None
        status = ToolCallStatus.OK
        required = tool.spec.input_schema.get("required", [])
        missing = [
            k for k in (required if isinstance(required, list) else []) if k not in arguments
        ]
        if missing:
            status, error = ToolCallStatus.ERROR, f"missing required arguments: {missing}"
        else:
            try:
                output = await asyncio.wait_for(
                    tool.handler(arguments), timeout=tool.spec.timeout_seconds
                )
            except TimeoutError:
                status, error = ToolCallStatus.TIMEOUT, "timed out"
            except Exception as exc:  # noqa: BLE001 - registry boundary converts to a record
                status, error = ToolCallStatus.ERROR, f"{type(exc).__name__}: {exc}"
        record = ToolCallRecord(
            tool_call_id=new_tool_call_id(),
            tool=name,
            run_id=run_id,
            subject_id=subject_id,
            idempotency_key=idempotency_key,
            input=arguments,
            output=output,
            status=status,
            error=error,
            started_at=started,
            finished_at=started + timedelta(seconds=time.perf_counter() - t0),
        )
        self._records[record.tool_call_id] = record
        self._by_key[idempotency_key] = record.tool_call_id
        return record

    async def get_record(self, tool_call_id: ToolCallId) -> ToolCallRecord | None:
        return self._records.get(tool_call_id)

    async def as_mcp_server(self) -> MCPServer:
        return MCPServer(
            name="kinship-tools",
            version="0.1.0",
            transport="stdio",
            tools=tuple(await self.list_tools()),
        )


# =========================================================================== escalation
class MaxLevelEscalationPolicy:
    """Reference policy: level is the max of every signal's floor; one fixed escalation target.

    Satisfies the protocol invariants (pure, monotonic, floor-respecting, ungated EMERGENCY
    message). Real app policies add the app escalation tables and knowledge-base thresholds.
    """

    def __init__(
        self,
        *,
        app_id: str,
        target: EscalationTarget,
        safety_messages: Mapping[EscalationLevel, str],
        version: str = "reference-1",
    ) -> None:
        self._app_id = app_id
        self._target = target
        self._safety = dict(safety_messages)
        self._version = version

    @property
    def app_id(self) -> str:
        return self._app_id

    @property
    def version(self) -> str:
        return self._version

    def decide(self, incident: Incident, state: SubjectState) -> EscalationDecision:
        del state  # the reference policy depends only on the incident
        level = EscalationLevel.highest([s.floor for s in incident.signals])
        evidence = tuple(c for s in incident.signals for c in s.evidence)
        rationale = Claim(
            kind=ClaimKind.OBSERVATION,
            text=f"Signals {', '.join(s.code for s in incident.signals)} set level {level.value}.",
            citations=evidence,
            confidence=1.0,
        )
        action = {
            EscalationLevel.EMERGENCY: EscalationAction.ESCALATE_EMERGENCY,
            EscalationLevel.URGENT: EscalationAction.ESCALATE_HUMAN,
            EscalationLevel.ROUTINE: EscalationAction.ESCALATE_HUMAN,
            EscalationLevel.MONITOR: EscalationAction.WATCH_AND_WAIT,
            EscalationLevel.NONE: EscalationAction.INFORM_USER,
        }[level]
        escalating = action in {
            EscalationAction.ESCALATE_EMERGENCY,
            EscalationAction.ESCALATE_HUMAN,
        }
        safety = self._safety.get(level)
        return EscalationDecision(
            incident_id=incident.incident_id,
            action=action,
            level=level,
            targets=(self._target,) if escalating else (),
            requires_hitl=escalating,
            user_safety_message=None
            if safety is None
            else Claim(
                kind=ClaimKind.RECOMMENDATION, text=safety, citations=evidence, confidence=1.0
            ),
            rationale=(rationale,),
            policy_version=self._version,
            decided_at=incident.opened_at,
        )
