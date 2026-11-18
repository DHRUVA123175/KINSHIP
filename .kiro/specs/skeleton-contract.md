# Spec: Skeleton Contract

Status: Accepted (Phase 0). Implemented in `kinship/skeleton/contracts.py` (Phase 1).
Source: KINSHIP Master Architecture, sections 4.2.6, 4.2.7, 4.2.11, 4.3, 4.5.
Owners: skeleton maintainers. Any change here requires a matching change to every app that
implements the protocol, and a changelog entry at the bottom of this file.

## 1. Purpose

KINSHIP is one skeleton that spawns two products. The skeleton owns the outer LangGraph
graph, the memory tiers, the tool registry, the channel adapters, and the audit trail. An app
is allowed to supply exactly five things: a worker roster, verifiers for those workers, a
persona, a knowledge base, and an escalation policy, plus a choice of channels. The six
protocols below are the only seams between the skeleton and an app. If an app needs behaviour
that cannot be expressed through these protocols, the protocol changes first (in this file),
never the skeleton internals.

| Protocol | Implemented by | Consumed by |
|---|---|---|
| `Worker` | apps (`kinship/apps/*/workers/`) | Executor node |
| `Verifier` | apps (`kinship/apps/*/verifiers/`) | Verifier-critic stage of each worker branch |
| `Channel` | skeleton (`kinship/skeleton/channels/`) | Inbound router, channel adapter node |
| `ToolRegistry` | skeleton (`kinship/skeleton/tools/registry.py`) | Workers, verifiers, MCP server |
| `MemoryBackend` | skeleton (`kinship/skeleton/memory/`) | Subject loader, reflector, memory writer |
| `EscalationPolicy` | apps (`kinship/apps/*/policies.py`) | Escalation handler node |

## 2. Design rules that apply to every protocol

1. Protocols are `typing.Protocol` classes decorated with `@runtime_checkable` only where the
   registry needs an `isinstance` check at startup (Worker, Verifier, Channel). Structural typing
   is checked statically by `pyright --strict`.
2. Every I/O method is `async def`. No protocol method may block the event loop. CPU-heavy work
   (OCR, embedding) is pushed to `asyncio.to_thread` or a process pool inside the implementation.
3. All data crossing a protocol boundary is a Pydantic v2 model with
   `model_config = ConfigDict(frozen=True, extra="forbid")`. No bare `dict` crosses a seam.
   JSON-shaped payloads use the `JsonValue` alias from `pydantic`.
4. Identifiers are typed `NewType`s over `str` (UUIDv7 rendered as text) so a `SubjectId` can never
   be passed where an `EventId` is expected.
5. Time is always timezone-aware UTC (`datetime` with `tzinfo=UTC`). Implementations receive a
   `Clock` instead of calling `datetime.now()` so that tests and replays are deterministic.
6. Failures are typed. Implementations raise subclasses of `KinshipError` (section 9) and never
   swallow exceptions. Expected negative outcomes (verification fail, no escalation) are values,
   not exceptions.
7. Every user-facing statement produced through these protocols is a `Claim` carrying at least one
   `Citation`. See `.kiro/steering/citation-policy.md`.

## 3. Shared types

```python
from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, NewType, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, JsonValue

SubjectId = NewType("SubjectId", str)
EventId = NewType("EventId", str)
ToolCallId = NewType("ToolCallId", str)
ClaimId = NewType("ClaimId", str)
RunId = NewType("RunId", str)
DocumentUri = NewType("DocumentUri", str)  # kb://<app>/<collection>/<doc>@<version>#<anchor>

AppId = Literal["a_family_caregiver", "b_post_discharge"]
ChannelName = Literal["web", "whatsapp", "sms", "ussd"]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Clock(Protocol):
    def now(self) -> datetime: ...


class CitationSource(StrEnum):
    EVENT = "event"  # a row in the event log
    TOOL_CALL = "tool_call"  # a recorded tool invocation and its output
    DOCUMENT = "document"  # a retrieved, versioned knowledge-base document


class Citation(Frozen):
    source: CitationSource
    ref: EventId | ToolCallId | DocumentUri
    locator: str | None = None  # JSON pointer into the payload, or a section anchor
    quote: str | None = Field(default=None, max_length=500)
    retrieved_at: datetime


class ClaimKind(StrEnum):
    OBSERVATION = "observation"  # "Mom reported dizziness on 3 of the last 7 days."
    SOURCED_FACT = "sourced_fact"  # "Lisinopril and spironolactone can raise potassium."
    RECOMMENDATION = "recommendation"  # "Ask the cardiologist about ... at Thursday's visit."
    QUESTION = "question"  # a question back to the user; still cites what prompted it


class Claim(Frozen):
    claim_id: ClaimId
    kind: ClaimKind
    text: str = Field(min_length=1, max_length=2000)
    citations: Annotated[tuple[Citation, ...], Field(min_length=1)]
    confidence: float = Field(ge=0.0, le=1.0)


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    BLOCKING = "blocking"


class Defect(Frozen):
    code: str  # stable machine code, e.g. "CITATION_UNRESOLVED"
    severity: Severity
    message: str
    claim_id: ClaimId | None = None
```

## 4. Protocol: `Worker`

Responsibility: perform one bounded unit of domain reasoning for one subject (check a med
change, triage a symptom, draft a sibling update) and return cited claims plus proposed memory
writes. A worker never writes to memory, never sends to a channel, and never escalates on its
own authority. It proposes; the skeleton disposes.

```python
class PlanStepRef(Frozen):
    plan_id: str
    step_id: str
    goal: str
    inputs: Mapping[str, JsonValue]


class WorkerContext(Frozen):
    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    run_id: RunId
    app_id: AppId
    subject_id: SubjectId
    step: PlanStepRef
    attempt: int = Field(ge=1)  # 1 on first run, +1 per verifier-driven retry
    prior_defects: tuple[Defect, ...] = ()  # defects from the previous attempt, if any
    tools: ToolRegistry  # already scoped to Worker.required_tools
    llm: LLMGateway  # provider-agnostic, budget-enforcing chat model handle
    clock: Clock
    token_budget: int = Field(gt=0)
    deadline: datetime


class EventDraft(Frozen):
    kind: str  # must be a registered EventKind (memory-tiers.md)
    payload: Mapping[str, JsonValue]
    citations: tuple[Citation, ...]


class EscalationSignal(Frozen):
    code: str  # e.g. "RED_FLAG_CHEST_PAIN", "TEACH_BACK_FAILED"
    observed_at: datetime
    evidence: Annotated[tuple[Citation, ...], Field(min_length=1)]
    worker_assessed_level: EscalationLevel


class WorkerStatus(StrEnum):
    OK = "ok"
    NEEDS_ESCALATION = "needs_escalation"
    INSUFFICIENT_DATA = "insufficient_data"  # a valid, honest outcome; never padded with guesses
    FAILED = "failed"


class WorkerResult(Frozen):
    worker: str
    step_id: str
    attempt: int
    status: WorkerStatus
    claims: tuple[Claim, ...]
    proposed_events: tuple[EventDraft, ...] = ()
    escalation_signals: tuple[EscalationSignal, ...] = ()
    tool_calls: tuple[ToolCallId, ...] = ()
    tokens_used: int = Field(ge=0)


@runtime_checkable
class Worker(Protocol):
    name: str  # unique within an app roster, snake_case
    version: str  # semver; recorded on every WorkerResult event
    description: str  # read by the Planner when building plans
    required_tools: Sequence[str]  # names registered in the ToolRegistry

    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult: ...
```

Rules:

- `run` must be idempotent for a given `(run_id, step_id, attempt)`. LangGraph replays nodes on
  resume after an interrupt; a worker that has already called an external side-effecting tool
  must find the recorded `ToolCallRecord` and reuse it (the registry enforces this via
  idempotency keys).
- `required_tools` is enforced: `ctx.tools` only contains those tools. Calling anything else
  raises `ToolNotPermittedError`.
- On attempt > 1, the worker must address every `prior_defects` entry or return
  `INSUFFICIENT_DATA`. Repeating a defect is itself a defect (`DEFECT_REPEATED`).
- `FAILED` is reserved for infrastructure failure after internal retries. Domain uncertainty is
  `INSUFFICIENT_DATA`.

## 5. Protocol: `Verifier`

Responsibility: independently check one worker's result before anything downstream can see
it. Verifiers are adversarial by construction: different prompt, temperature 0, and where
possible a different evidence path (re-query the tool rather than trusting the worker's call).

```python
class Verdict(StrEnum):
    PASS = "pass"
    FAIL = "fail"  # retry the worker with defects
    ESCALATE = "escalate"  # do not retry; route to HITL (unsafe or unverifiable)


class Verification(Frozen):
    verifier: str
    target_worker: str
    step_id: str
    attempt: int
    verdict: Verdict
    defects: tuple[Defect, ...]
    evidence: tuple[Citation, ...]  # what the verifier itself checked against
    checked_at: datetime


@runtime_checkable
class Verifier(Protocol):
    name: str
    target_worker: str  # Worker.name this verifier guards
    max_retries: int  # worker re-runs allowed before HITL; see verifier-policies.md

    async def verify(self, result: WorkerResult, state: SubjectState) -> Verification: ...
```

Rules:

- `PASS` requires zero `BLOCKING` defects. `WARNING` defects pass but are surfaced in the audit trail.
- Every worker in a roster must have exactly one verifier. Startup fails otherwise
  (`RosterIncompleteError`). There is no "trusted" worker.
- Verifiers may call tools through their own scoped registry and must cite what they checked.

## 6. Protocol: `Channel`

Responsibility: translate between a transport (SSE, Twilio WhatsApp, Twilio SMS, Africa's
Talking USSD) and the graph's typed events and token stream. Channels own formatting limits
(160-char SMS segments, USSD menu depth), never content.

The design doc sketches `send(stream) -> None` and `receive() -> InboundEvent`. This spec
deliberately extends both: `send` needs an explicit recipient and must return a receipt for the
audit log, and `receive` is push-driven (webhooks), so it parses a raw inbound request rather
than polling.

```python
class TokenKind(StrEnum):
    TEXT = "text"
    CITATION = "citation"  # marker binding preceding text to a Claim
    STATUS = "status"  # progress, e.g. "checking interactions"
    END = "end"


class Token(Frozen):
    kind: TokenKind
    text: str = ""
    claim_id: ClaimId | None = None


class Recipient(Frozen):
    subject_id: SubjectId
    address: str  # E.164 phone, web session id, or USSD session id
    locale: str  # BCP 47, e.g. "en-US", "sw-KE"


class ChannelCapabilities(Frozen):
    streaming: bool
    max_message_chars: int | None
    rich_text: bool
    session_based: bool  # USSD


class DeliveryReceipt(Frozen):
    channel: ChannelName
    provider_message_ids: tuple[str, ...]
    delivered_at: datetime
    segments: int


class RawInbound(Frozen):
    channel: ChannelName
    headers: Mapping[str, str]
    body: bytes
    received_at: datetime


@runtime_checkable
class Channel(Protocol):
    name: ChannelName
    capabilities: ChannelCapabilities

    async def send(
        self, stream: AsyncIterator[Token], *, recipient: Recipient
    ) -> DeliveryReceipt: ...
    async def receive(self, raw: RawInbound) -> InboundEvent: ...
```

Rules:

- `receive` must verify the provider signature (Twilio `X-Twilio-Signature`, Africa's Talking
  shared secret) before parsing. Unsigned input raises `InboundAuthError`.
- Non-streaming channels buffer the stream and segment at sentence boundaries. They must never
  drop `CITATION` tokens silently; SMS renders citations as a short reference code that resolves
  in the web audit view.

## 7. Protocol: `ToolRegistry`

Responsibility: the single gateway between agents and the outside world, exposed internally as
a Python object and externally as an MCP server (`.kiro/mcp/kinship-tools.mcp.json`). Every call
is recorded, so every tool output can be cited.

```python
class SideEffect(StrEnum):
    READ = "read"  # pure lookup, safe to retry
    WRITE = "write"  # changes KINSHIP-owned state
    EXTERNAL_SEND = "external_send"  # reaches a human outside the system; HITL-gated


class ToolSpec(Frozen):
    name: str
    description: str
    input_schema: Mapping[str, JsonValue]  # JSON Schema, generated from a Pydantic model
    output_schema: Mapping[str, JsonValue]
    side_effect: SideEffect
    timeout_seconds: float = Field(gt=0)


class ToolCallStatus(StrEnum):
    OK = "ok"
    ERROR = "error"
    TIMEOUT = "timeout"


class ToolCallRecord(Frozen):
    tool_call_id: ToolCallId
    tool: str
    run_id: RunId
    subject_id: SubjectId
    idempotency_key: str
    input: Mapping[str, JsonValue]
    output: JsonValue | None
    status: ToolCallStatus
    error: str | None = None
    started_at: datetime
    finished_at: datetime


class ToolRegistry(Protocol):
    def list_tools(self) -> Sequence[ToolSpec]: ...
    def scoped(self, allowed: Sequence[str]) -> ToolRegistry: ...

    async def call(
        self,
        name: str,
        arguments: Mapping[str, JsonValue],
        *,
        run_id: RunId,
        subject_id: SubjectId,
        idempotency_key: str,
    ) -> ToolCallRecord: ...

    async def get_record(self, tool_call_id: ToolCallId) -> ToolCallRecord | None: ...
```

Rules:

- `call` validates `arguments` against `input_schema` and the output against `output_schema`.
  Schema violations are `ToolCallStatus.ERROR` records, not exceptions, so they stay auditable.
- A repeated `idempotency_key` returns the stored record without re-invoking the tool.
- `EXTERNAL_SEND` tools refuse to run unless the graph state holds an approved HITL decision for
  the same `idempotency_key` (`HitlApprovalMissingError`).

## 8. Protocol: `MemoryBackend`

Responsibility: own the persistent memory tiers (event log, derived state, episodic store) for
every subject. Working memory is LangGraph state and is deliberately not part of this protocol.
Schemas are in `.kiro/specs/memory-tiers.md`.

```python
class Event(Frozen):
    event_id: EventId
    subject_id: SubjectId
    seq: int = Field(ge=1)  # gapless, per subject
    kind: str
    payload: Mapping[str, JsonValue]
    citations: tuple[Citation, ...]
    actor: str  # "user:<id>", "worker:<name>@<version>", "system:<node>"
    occurred_at: datetime
    recorded_at: datetime
    causation_id: EventId | None
    correlation_id: RunId
    prev_hash: str  # SHA-256 hash chain for tamper evidence
    hash: str


class DerivedState(Frozen):
    subject_id: SubjectId
    computed_through_seq: int
    care_plan: CarePlan
    medications: tuple[MedicationEntry, ...]
    baselines: Mapping[str, Baseline]
    open_flags: tuple[Flag, ...]
    drift_profile: DriftProfile | None
    last_reflection_at: datetime | None


class EpisodicMemory(Frozen):
    memory_id: str
    subject_id: SubjectId
    source_event_id: EventId
    text: str
    score: float


class SubjectState(Frozen):
    subject_id: SubjectId
    app_id: AppId
    timezone: str  # IANA, e.g. "America/Chicago"
    locale: str
    derived: DerivedState
    recent_events: tuple[Event, ...]
    recalled: tuple[EpisodicMemory, ...]


class MemoryBackend(Protocol):
    async def append(
        self,
        subject_id: SubjectId,
        drafts: Sequence[EventDraft],
        *,
        actor: str,
        correlation_id: RunId,
        expected_last_seq: int,
    ) -> Sequence[Event]: ...

    async def read_events(
        self,
        subject_id: SubjectId,
        *,
        after_seq: int = 0,
        kinds: Sequence[str] | None = None,
        since: datetime | None = None,
        limit: int = 500,
    ) -> Sequence[Event]: ...

    async def get_event(self, event_id: EventId) -> Event | None: ...
    async def load_derived(self, subject_id: SubjectId) -> DerivedState: ...
    async def recompute_derived(self, subject_id: SubjectId) -> DerivedState: ...
    async def recall(
        self, subject_id: SubjectId, query: str, *, k: int = 8
    ) -> Sequence[EpisodicMemory]: ...
    async def load_subject(self, subject_id: SubjectId, *, recent: int = 50) -> SubjectState: ...
```

Rules:

- `append` is the only write path. It is atomic for the batch, enforces optimistic concurrency
  via `expected_last_seq` (`ConcurrentAppendError` on mismatch), extends the hash chain, updates
  derived state in the same transaction, and enqueues episodic embedding after commit.
- There is no `update_event` or `delete_event`. Corrections are new events of kind
  `correction` that reference the corrected `event_id` via `causation_id`.
- `recall` is always filtered by `subject_id` at the store level, not post-filtered.
  Cross-subject leakage is a P0 incident.

## 9. Protocol: `EscalationPolicy`

Responsibility: turn escalation signals into a decision: how urgent, who to notify, through
which channel, by when, and whether a human must confirm first. One policy per app; the rules
are in `.kiro/steering/escalation-policy.md` and each app spec.

```python
class EscalationLevel(StrEnum):
    NONE = "none"
    MONITOR = "monitor"  # note it, recheck at next touchpoint
    ROUTINE = "routine"  # contact care team within days
    URGENT = "urgent"  # same day
    EMERGENCY = "emergency"  # now; show emergency instructions immediately


class EscalationTarget(Frozen):
    role: str  # "caregiver", "sibling", "pcp", "chw", "chw_supervisor", "facility"
    contact_ref: str  # opaque id resolved by the channel layer, never a raw number in logs
    channel: ChannelName


class EscalationDecision(Frozen):
    level: EscalationLevel
    targets: tuple[EscalationTarget, ...]
    respond_by: datetime | None
    requires_hitl: bool
    user_safety_message: Claim | None  # shown to the user immediately, never HITL-gated
    rationale: Annotated[tuple[Claim, ...], Field(min_length=1)]
    policy_version: str


class EscalationPolicy(Protocol):
    app_id: AppId
    version: str

    async def evaluate(
        self, signals: Sequence[EscalationSignal], state: SubjectState
    ) -> EscalationDecision: ...
```

Rules:

- Monotonic: adding a signal can never lower the decided level (property-tested in
  `.kiro/pbt/triage-invariants.py`).
- The final level is `max(policy rules, worker_assessed_level)` for every signal. An LLM may
  raise a level; it may never lower one produced by a deterministic rule.
- `EMERGENCY` always sets `user_safety_message` and `requires_hitl=True` for third-party
  notifications only. The user-facing safety message is delivered without waiting for a human.

## 10. Errors

```python
class KinshipError(Exception): ...


class RosterIncompleteError(KinshipError): ...


class ToolNotPermittedError(KinshipError): ...


class HitlApprovalMissingError(KinshipError): ...


class InboundAuthError(KinshipError): ...


class ConcurrentAppendError(KinshipError): ...


class CitationUnresolvedError(KinshipError): ...


class TokenBudgetExceededError(KinshipError): ...
```

## 11. Acceptance criteria for the implementation (Phase 1)

1. `kinship/skeleton/contracts.py` contains every symbol above with identical names and signatures.
2. `pyright --strict` passes, and a contract test asserts that each app's roster objects satisfy
   `isinstance(x, Worker)` / `isinstance(x, Verifier)`.
3. A test asserts every Worker has exactly one Verifier.
4. Constructing a `Claim` with zero citations raises `ValidationError`.

## Changelog

- Phase 0: initial contract. Extended the design doc's `Channel` signature with `recipient`,
  `DeliveryReceipt`, and push-style `receive(raw)`.
