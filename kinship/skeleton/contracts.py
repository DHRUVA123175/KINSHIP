"""The six skeleton protocols and every schema that crosses them.

Worker, Verifier, Channel, ToolRegistry, MemoryBackend, EscalationPolicy.

Authoritative spec:
``.kiro/specs/skeleton-contract/requirements.md``. Any change here starts as a change to
that spec. Rules that apply to everything in this module:

* Value objects are frozen Pydantic v2 models that forbid extra keys (``Frozen``).
* Every I/O method is ``async``. ``EscalationPolicy.decide`` is pure and deterministic, so it is
  synchronous by design.
* Every user-facing statement is a ``Claim`` with at least one ``Citation``.
* Times are aware UTC datetimes; identifiers are typed UUIDs.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Protocol, Self, runtime_checkable
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain_core.language_models import BaseChatModel
from pydantic import (
    AfterValidator,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    TypeAdapter,
    field_validator,
    model_validator,
)

from kinship.skeleton.types import (
    ClaimId,
    Clock,
    EventId,
    Frozen,
    JsonObject,
    MemoryId,
    PlanId,
    RunId,
    SubjectId,
    ToolCallId,
    UtcDatetime,
    new_claim_id,
    new_event_id,
    new_memory_id,
    new_plan_id,
    truncate_to,
    uuid7,
)

__all__ = [
    "INBOUND_EVENT_ADAPTER",
    "AppId",
    "AuditError",
    "AuditTrail",
    "Channel",
    "ChannelEvent",
    "ChannelName",
    "Citation",
    "CitationSource",
    "Claim",
    "ClaimId",
    "ClaimKind",
    "CloseFlag",
    "Defect",
    "DeliveryReceipt",
    "DerivedState",
    "EpisodicMemory",
    "EscalationAction",
    "EscalationDecision",
    "EscalationLevel",
    "EscalationPolicy",
    "EscalationSignal",
    "EscalationTarget",
    "Event",
    "EventId",
    "EventSource",
    "EventSourceKind",
    "Flag",
    "InboundEvent",
    "Incident",
    "LLMExchange",
    "MCPServer",
    "MarkReflected",
    "MemoryBackend",
    "MemoryId",
    "MergeSection",
    "OpenFlag",
    "Plan",
    "PlanStep",
    "Recipient",
    "ScheduledWake",
    "SetSection",
    "Severity",
    "SideEffect",
    "StateChange",
    "StateMutation",
    "StoredEvent",
    "Subject",
    "SubjectId",
    "SubjectState",
    "Token",
    "TokenKind",
    "Tool",
    "ToolCallRecord",
    "ToolCallStatus",
    "ToolCallTrace",
    "ToolHandler",
    "ToolRegistry",
    "ToolSpec",
    "UserTurn",
    "Verdict",
    "Verification",
    "Verifier",
    "Worker",
    "WorkerContext",
    "WorkerResult",
    "WorkerStatus",
]

# =========================================================================== vocabulary
AppId = Annotated[str, StringConstraints(pattern=r"^[a-z]_[a-z0-9_]{2,62}$")]
"""App identifier, e.g. ``a_family_caregiver``. Open set: new variants come from the skeleton."""

SnakeName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
"""Machine name for event types, workers, tools, and nodes."""

ChannelName = Literal["web", "whatsapp", "sms", "ussd"]

PROMPT_LIMIT = 4000
RESPONSE_LIMIT = 4000
ERROR_LIMIT = 1000
QUOTE_LIMIT = 500

PromptText = Annotated[str, AfterValidator(truncate_to(PROMPT_LIMIT))]
ResponseText = Annotated[str, AfterValidator(truncate_to(RESPONSE_LIMIT))]
ErrorText = Annotated[str, AfterValidator(truncate_to(ERROR_LIMIT))]


# =========================================================================== citations
class CitationSource(StrEnum):
    """The only three things a claim may cite (citation-policy.md, section 1)."""

    EVENT = "event"
    TOOL_CALL = "tool_call"
    DOCUMENT = "document"


class Citation(Frozen):
    """A pointer from a claim to the event, tool call, or versioned document that supports it.

    ``ref`` is a UUID string for events and tool calls, and a ``kb://<app>/<path>@<version>``
    URI for documents. Resolution (does it exist, for this subject) is the verifier's job; this
    model only guarantees the reference is well formed.
    """

    source: CitationSource
    ref: str = Field(min_length=1, max_length=500)
    locator: str | None = Field(default=None, max_length=500)
    quote: str | None = Field(default=None, max_length=QUOTE_LIMIT)
    retrieved_at: UtcDatetime

    @model_validator(mode="after")
    def _ref_matches_source(self) -> Self:
        if self.source is CitationSource.DOCUMENT:
            if not self.ref.startswith("kb://") or "@" not in self.ref:
                msg = "document citations must be kb://<app>/<path>@<version>[#anchor]"
                raise ValueError(msg)
        else:
            UUID(self.ref)  # raises ValueError for anything that is not a UUID
        return self

    def ref_uuid(self) -> UUID:
        """The referenced id for EVENT and TOOL_CALL citations."""
        if self.source is CitationSource.DOCUMENT:
            msg = "document citations do not reference a UUID"
            raise ValueError(msg)
        return UUID(self.ref)

    @classmethod
    def to_event(cls, event_id: EventId, *, at: datetime, locator: str | None = None) -> Citation:
        return cls(source=CitationSource.EVENT, ref=str(event_id), locator=locator, retrieved_at=at)

    @classmethod
    def to_tool_call(cls, tool_call_id: ToolCallId, *, at: datetime) -> Citation:
        return cls(source=CitationSource.TOOL_CALL, ref=str(tool_call_id), retrieved_at=at)

    @classmethod
    def to_document(cls, uri: str, *, at: datetime, quote: str | None = None) -> Citation:
        return cls(source=CitationSource.DOCUMENT, ref=uri, quote=quote, retrieved_at=at)


class ClaimKind(StrEnum):
    OBSERVATION = "observation"
    SOURCED_FACT = "sourced_fact"
    RECOMMENDATION = "recommendation"
    QUESTION = "question"


class Claim(Frozen):
    """One user-facing statement. It cannot exist without at least one citation."""

    claim_id: ClaimId = Field(default_factory=new_claim_id)
    kind: ClaimKind
    text: str = Field(min_length=1, max_length=2000)
    citations: tuple[Citation, ...] = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)


# =========================================================================== audit trail
class EventSourceKind(StrEnum):
    USER = "user"
    WORKER = "worker"
    TOOL = "tool"
    CHANNEL = "channel"
    SYSTEM = "system"
    HOOK = "hook"


class EventSource(Frozen):
    """Who produced a record: ``worker:med_safety@1.2.0``, ``channel:sms``, ``user:<id>``."""

    kind: EventSourceKind
    name: str = Field(min_length=1, max_length=200)

    def __str__(self) -> str:
        return f"{self.kind.value}:{self.name}"


class ToolCallStatus(StrEnum):
    OK = "ok"
    ERROR = "error"
    TIMEOUT = "timeout"


class ToolCallTrace(Frozen):
    """Summary of one tool call inside an audit trail; the full record is a ToolCallRecord."""

    tool_call_id: ToolCallId
    tool: SnakeName
    status: ToolCallStatus
    duration_ms: float = Field(ge=0.0)
    error: ErrorText | None = None


class LLMExchange(Frozen):
    """One model call. Prompt and response are truncated so audit rows stay bounded."""

    model: str = Field(min_length=1, max_length=200)
    purpose: str = Field(min_length=1, max_length=200)
    prompt: PromptText
    response: ResponseText
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    prompt_tokens: int | None = Field(default=None, ge=0)
    completion_tokens: int | None = Field(default=None, ge=0)
    duration_ms: float = Field(ge=0.0)


class AuditError(Frozen):
    type: str = Field(min_length=1, max_length=200)
    message: ErrorText
    at: UtcDatetime


class AuditTrail(Frozen):
    """The reasoning trace that produced a record. Stored as the ``audit`` JSON of every event.

    Captures the node and worker, every tool call, every model exchange (truncated), the
    citations used, timing, and errors. Never optional: an event without an audit trail cannot
    be constructed.
    """

    run_id: RunId | None = None
    node: str | None = Field(default=None, max_length=100)
    worker: str | None = Field(default=None, max_length=100)
    tool_calls: tuple[ToolCallTrace, ...] = ()
    llm_exchanges: tuple[LLMExchange, ...] = ()
    citations: tuple[Citation, ...] = ()
    started_at: UtcDatetime
    finished_at: UtcDatetime
    errors: tuple[AuditError, ...] = ()

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.finished_at < self.started_at:
            msg = "finished_at precedes started_at"
            raise ValueError(msg)
        return self

    @property
    def duration_ms(self) -> float:
        return (self.finished_at - self.started_at).total_seconds() * 1000.0

    @classmethod
    def instant(cls, at: datetime, *, node: str, run_id: RunId | None = None) -> AuditTrail:
        """Trail for a record produced without model or tool work (e.g. a user report)."""
        return cls(run_id=run_id, node=node, started_at=at, finished_at=at)


# =========================================================================== events
class Event(Frozen):
    """A time-stamped fact about one subject, as submitted for appending.

    ``timestamp`` is when it happened in the world. The store assigns ``seq``, ``recorded_at``,
    and the hash chain, producing a ``StoredEvent``.
    """

    event_id: EventId = Field(default_factory=new_event_id)
    subject_id: SubjectId
    event_type: SnakeName
    timestamp: UtcDatetime
    payload: JsonObject = Field(default_factory=dict[str, JsonValue])
    source: EventSource
    audit: AuditTrail
    citations: tuple[Citation, ...] = ()
    causation_id: EventId | None = None
    correlation_id: RunId | None = None


class StoredEvent(Event):
    """An event as persisted: gapless per-subject ``seq`` and a SHA-256 hash chain."""

    seq: int = Field(ge=1)
    recorded_at: UtcDatetime
    prev_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    hash: str = Field(pattern=r"^[0-9a-f]{64}$")


# =========================================================================== subjects and state
def _valid_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        msg = f"unknown IANA timezone {value!r}"
        raise ValueError(msg) from exc
    return value


IanaTimezone = Annotated[str, AfterValidator(_valid_timezone)]
Bcp47Locale = Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")]
DerivedSection = Literal["profile", "baseline", "current_plan"]


class Subject(Frozen):
    """The care recipient (App A) or discharged patient (App B). Carries no direct identifiers:
    names and phone numbers live in the contact directory, referenced by id."""

    subject_id: SubjectId
    app_id: AppId
    timezone: IanaTimezone
    locale: Bcp47Locale
    created_at: UtcDatetime
    profile: JsonObject = Field(default_factory=dict[str, JsonValue])


class EscalationLevel(StrEnum):
    """Ordered escalation levels. Compare with ``rank``; never compare strings."""

    NONE = "none"
    MONITOR = "monitor"
    ROUTINE = "routine"
    URGENT = "urgent"
    EMERGENCY = "emergency"

    @property
    def rank(self) -> int:
        return _LEVEL_RANK[self]

    @classmethod
    def highest(cls, levels: Sequence[EscalationLevel]) -> EscalationLevel:
        return max(levels, key=lambda lvl: lvl.rank, default=cls.NONE)


_LEVEL_RANK: dict[EscalationLevel, int] = {lvl: i for i, lvl in enumerate(EscalationLevel)}


class Flag(Frozen):
    """An open concern on a subject, with the evidence that opened it."""

    flag_id: str = Field(pattern=r"^[a-z0-9_:-]{1,100}$")
    code: str = Field(min_length=1, max_length=100)
    level: EscalationLevel
    opened_at: UtcDatetime
    review_by: UtcDatetime | None = None
    evidence: tuple[Citation, ...] = Field(min_length=1)


class DerivedState(Frozen):
    """Current state of a subject, recomputable at any time by replaying its event log.

    ``version`` increases by one per mutation; ``computed_through`` is the journal event that
    produced this version.
    """

    subject_id: SubjectId
    app_id: AppId
    profile: JsonObject
    baseline: JsonObject
    current_plan: JsonObject
    open_flags: tuple[Flag, ...]
    last_reflected_at: UtcDatetime | None
    version: int = Field(ge=0)
    computed_through: EventId


class SetSection(Frozen):
    """Replace one JSON section of derived state."""

    op: Literal["set"] = "set"
    section: DerivedSection
    value: JsonObject


class MergeSection(Frozen):
    """Shallow-merge keys into one JSON section of derived state."""

    op: Literal["merge"] = "merge"
    section: DerivedSection
    value: JsonObject = Field(min_length=1)


class OpenFlag(Frozen):
    """Open a flag, or refresh it if a flag with the same id is already open."""

    op: Literal["open_flag"] = "open_flag"
    flag: Flag


class CloseFlag(Frozen):
    """Close an open flag. Closing a flag that is not open is an invalid mutation."""

    op: Literal["close_flag"] = "close_flag"
    flag_id: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=500)


class MarkReflected(Frozen):
    """Record that a reflection ran. Time may not move backwards."""

    op: Literal["mark_reflected"] = "mark_reflected"
    at: UtcDatetime


StateChange = Annotated[
    SetSection | MergeSection | OpenFlag | CloseFlag | MarkReflected,
    Field(discriminator="op"),
]


class StateMutation(Frozen):
    """A journaled change to derived state, applied with optimistic concurrency.

    The memory backend writes a ``derived_state_mutated`` event carrying this mutation and the
    resulting state in the same transaction, so derived state remains a function of the log.
    """

    expected_version: int = Field(ge=0)
    changes: tuple[StateChange, ...] = Field(min_length=1)
    reason: str = Field(min_length=1, max_length=500)
    timestamp: UtcDatetime
    source: EventSource
    audit: AuditTrail
    caused_by: EventId | None = None
    correlation_id: RunId | None = None


class EpisodicMemory(Frozen):
    """A semantically searchable rendering of one event. ``score`` is set only on recall.

    The vector store never holds a fact the log does not: ``source_event_id`` must name an
    existing event of the same subject, and recall results are cited through that event.
    """

    memory_id: MemoryId = Field(default_factory=new_memory_id)
    subject_id: SubjectId
    source_event_id: EventId
    event_type: SnakeName
    text: str = Field(min_length=1, max_length=4000)
    occurred_at: UtcDatetime
    score: float | None = Field(default=None, ge=-1.0, le=1.0)


class SubjectState(Frozen):
    """Everything loaded for one subject at the start of a run (read-only during the run)."""

    subject: Subject
    derived: DerivedState
    recent_events: tuple[StoredEvent, ...]
    recalled: tuple[EpisodicMemory, ...] = ()

    @model_validator(mode="after")
    def _single_subject(self) -> Self:
        sid = self.subject.subject_id
        if self.derived.subject_id != sid or any(
            x.subject_id != sid for x in (*self.recent_events, *self.recalled)
        ):
            msg = "SubjectState mixes data from more than one subject"
            raise ValueError(msg)
        return self


# =========================================================================== plans
StepId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,40}$")]
MAX_PLAN_STEPS = 8


class PlanStep(Frozen):
    step_id: StepId
    worker: SnakeName
    goal: str = Field(min_length=1, max_length=1000)
    inputs: JsonObject = Field(default_factory=dict[str, JsonValue])
    depends_on: tuple[StepId, ...] = ()
    expected_output: str | None = Field(default=None, max_length=500)


class Plan(Frozen):
    """A DAG of worker steps. Validated acyclic with all dependencies present."""

    plan_id: PlanId = Field(default_factory=new_plan_id)
    run_id: RunId
    subject_id: SubjectId
    steps: tuple[PlanStep, ...] = Field(min_length=1, max_length=MAX_PLAN_STEPS)
    rationale: str = Field(min_length=1, max_length=2000)
    created_at: UtcDatetime

    @model_validator(mode="after")
    def _valid_dag(self) -> Self:
        ids = [s.step_id for s in self.steps]
        if len(set(ids)) != len(ids):
            msg = "duplicate step_id in plan"
            raise ValueError(msg)
        known = set(ids)
        for step in self.steps:
            missing = set(step.depends_on) - known
            if missing or step.step_id in step.depends_on:
                msg = f"step {step.step_id} has invalid dependencies {sorted(missing) or 'self'}"
                raise ValueError(msg)
        self.waves()  # raises on cycles
        return self

    def waves(self) -> tuple[tuple[PlanStep, ...], ...]:
        """Group steps into dependency waves; steps within a wave can run in parallel."""
        remaining = {s.step_id: s for s in self.steps}
        done: set[str] = set()
        waves: list[tuple[PlanStep, ...]] = []
        while remaining:
            ready = tuple(s for s in remaining.values() if set(s.depends_on) <= done)
            if not ready:
                msg = f"plan has a dependency cycle among {sorted(remaining)}"
                raise ValueError(msg)
            waves.append(ready)
            for s in ready:
                done.add(s.step_id)
                del remaining[s.step_id]
        return tuple(waves)

    def ready_steps(self, completed: set[str]) -> tuple[PlanStep, ...]:
        return tuple(
            s for s in self.steps if s.step_id not in completed and set(s.depends_on) <= completed
        )


# =========================================================================== escalation
class EscalationSignal(Frozen):
    """One reason to consider escalating, with its evidence.

    ``rule_level`` is set when a deterministic knowledge-base rule matched; ``assessed_level`` is
    the worker's (possibly model-based) assessment. Policies may raise but never lower a rule level.
    """

    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,99}$")
    observed_at: UtcDatetime
    evidence: tuple[Citation, ...] = Field(min_length=1)
    rule_level: EscalationLevel | None = None
    assessed_level: EscalationLevel
    raised_by: str = Field(min_length=1, max_length=200)

    @property
    def floor(self) -> EscalationLevel:
        """The level this signal alone guarantees."""
        levels = (
            [self.assessed_level]
            if self.rule_level is None
            else [
                self.rule_level,
                self.assessed_level,
            ]
        )
        return EscalationLevel.highest(levels)


class Incident(Frozen):
    """The escalation question put to a policy: one or more signals about one subject."""

    incident_id: UUID = Field(default_factory=uuid7)
    subject_id: SubjectId
    signals: tuple[EscalationSignal, ...] = Field(min_length=1)
    opened_at: UtcDatetime
    run_id: RunId | None = None


class EscalationAction(StrEnum):
    """What the system does with the decision."""

    ESCALATE_EMERGENCY = "escalate_emergency"  # safety message now, third parties after HITL
    ESCALATE_HUMAN = "escalate_human"  # a human (CHW, clinician office, sibling) must act
    INFORM_USER = "inform_user"  # tell the user; nobody else is contacted
    WATCH_AND_WAIT = "watch_and_wait"  # record and recheck at the next touchpoint


_ALLOWED_ACTIONS: dict[EscalationLevel, frozenset[EscalationAction]] = {
    EscalationLevel.EMERGENCY: frozenset({EscalationAction.ESCALATE_EMERGENCY}),
    EscalationLevel.URGENT: frozenset({EscalationAction.ESCALATE_HUMAN}),
    EscalationLevel.ROUTINE: frozenset(
        {EscalationAction.ESCALATE_HUMAN, EscalationAction.INFORM_USER}
    ),
    EscalationLevel.MONITOR: frozenset({EscalationAction.WATCH_AND_WAIT}),
    EscalationLevel.NONE: frozenset({EscalationAction.INFORM_USER}),
}


class EscalationTarget(Frozen):
    role: Literal["caregiver", "sibling", "care_team", "chw", "chw_supervisor", "facility"]
    contact_ref: str = Field(min_length=1, max_length=200)  # opaque id, never a raw number
    channel: ChannelName


class EscalationDecision(Frozen):
    """Outcome of an EscalationPolicy. ``action`` and ``level`` must agree (validated).

    Invariants: EMERGENCY carries a user safety message; any third-party target requires HITL;
    ESCALATE_HUMAN names at least one target; non-escalating actions name none.
    """

    incident_id: UUID
    action: EscalationAction
    level: EscalationLevel
    targets: tuple[EscalationTarget, ...] = ()
    respond_by: UtcDatetime | None = None
    requires_hitl: bool
    user_safety_message: Claim | None = None
    rationale: tuple[Claim, ...] = Field(min_length=1)
    policy_version: str = Field(min_length=1, max_length=50)
    decided_at: UtcDatetime

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.action not in _ALLOWED_ACTIONS[self.level]:
            msg = f"action {self.action.value} is not allowed at level {self.level.value}"
            raise ValueError(msg)
        if self.level is EscalationLevel.EMERGENCY and self.user_safety_message is None:
            msg = "EMERGENCY decisions must carry a user_safety_message"
            raise ValueError(msg)
        if self.action is EscalationAction.ESCALATE_HUMAN and not self.targets:
            msg = "ESCALATE_HUMAN requires at least one target"
            raise ValueError(msg)
        if self.action in {EscalationAction.INFORM_USER, EscalationAction.WATCH_AND_WAIT} and (
            self.targets
        ):
            msg = f"{self.action.value} must not contact third parties"
            raise ValueError(msg)
        if self.targets and not self.requires_hitl:
            msg = "third-party targets require HITL confirmation"
            raise ValueError(msg)
        return self


# =========================================================================== worker / verifier
class WorkerStatus(StrEnum):
    OK = "ok"
    NEEDS_ESCALATION = "needs_escalation"
    INSUFFICIENT_DATA = "insufficient_data"
    FAILED = "failed"


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    BLOCKING = "blocking"


class Defect(Frozen):
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,63}$")
    severity: Severity
    message: str = Field(min_length=1, max_length=1000)
    claim_id: ClaimId | None = None


class WorkerResult(Frozen):
    """What a worker proposes. Nothing here takes effect until its verifier passes it."""

    worker: SnakeName
    step_id: StepId
    attempt: int = Field(ge=1)
    status: WorkerStatus
    claims: tuple[Claim, ...] = ()
    output: JsonObject | None = None
    proposed_events: tuple[Event, ...] = ()
    proposed_changes: tuple[StateChange, ...] = ()
    escalation_signals: tuple[EscalationSignal, ...] = ()
    tool_calls: tuple[ToolCallId, ...] = ()
    tokens_used: int = Field(ge=0)
    audit: AuditTrail

    @model_validator(mode="after")
    def _status_matches_signals(self) -> Self:
        if self.status is WorkerStatus.NEEDS_ESCALATION and not self.escalation_signals:
            msg = "NEEDS_ESCALATION requires at least one escalation signal"
            raise ValueError(msg)
        return self


class Verdict(StrEnum):
    PASS = "pass"  # noqa: S105 - a verdict, not a credential
    FAIL = "fail"
    ESCALATE = "escalate"


class Verification(Frozen):
    verifier: SnakeName
    target_worker: SnakeName
    step_id: StepId
    attempt: int = Field(ge=1)
    verdict: Verdict
    defects: tuple[Defect, ...] = ()
    evidence: tuple[Citation, ...] = ()
    checked_at: UtcDatetime

    @model_validator(mode="after")
    def _pass_has_no_blockers(self) -> Self:
        if self.verdict is Verdict.PASS and any(
            d.severity is Severity.BLOCKING for d in self.defects
        ):
            msg = "a PASS verdict cannot carry blocking defects"
            raise ValueError(msg)
        if self.verdict is Verdict.FAIL and not self.defects:
            msg = "a FAIL verdict must list the defects to fix"
            raise ValueError(msg)
        return self


# =========================================================================== channels
class TokenKind(StrEnum):
    TEXT = "text"
    CITATION = "citation"
    STATUS = "status"
    END = "end"


class Token(Frozen):
    kind: TokenKind
    text: str = ""
    claim_id: ClaimId | None = None
    citation: Citation | None = None

    @model_validator(mode="after")
    def _citation_tokens_carry_citation(self) -> Self:
        if self.kind is TokenKind.CITATION and self.citation is None:
            msg = "CITATION tokens must carry a citation"
            raise ValueError(msg)
        return self


class Recipient(Frozen):
    subject_id: SubjectId
    contact_ref: str = Field(min_length=1, max_length=200)  # resolved by the channel adapter
    locale: Bcp47Locale


class DeliveryReceipt(Frozen):
    channel: ChannelName
    provider_message_ids: tuple[str, ...]
    delivered_at: UtcDatetime
    segments: int = Field(ge=0)
    citations_rendered: int = Field(ge=0)


class _InboundBase(Frozen):
    inbound_id: UUID = Field(default_factory=uuid7)
    app_id: AppId
    subject_id: SubjectId
    received_at: UtcDatetime
    idempotency_key: str = Field(min_length=1, max_length=300)
    actor: EventSource


class UserTurn(_InboundBase):
    event_type: Literal["user_turn"] = "user_turn"
    channel: ChannelName
    text: str = Field(min_length=1, max_length=8000)
    # A pasted or uploaded document rather than a message. A discharge note lists danger signs
    # as instructions; it is parsed and taught from, not screened as a symptom report.
    attachment_kind: Literal["discharge_note"] | None = None


class ScheduledWake(_InboundBase):
    event_type: Literal["scheduled_wake"] = "scheduled_wake"
    hook: str = Field(min_length=1, max_length=100)
    wake_kind: SnakeName
    payload: JsonObject = Field(default_factory=dict[str, JsonValue])


class ChannelEvent(_InboundBase):
    event_type: Literal["channel_event"] = "channel_event"
    channel: ChannelName
    provider: str = Field(min_length=1, max_length=50)
    provider_message_id: str = Field(min_length=1, max_length=200)
    text: str | None = Field(default=None, max_length=8000)
    payload: JsonObject = Field(default_factory=dict[str, JsonValue])


InboundEvent = Annotated[UserTurn | ScheduledWake | ChannelEvent, Field(discriminator="event_type")]
"""Every stimulus that starts a run. Discriminated on ``event_type``."""

INBOUND_EVENT_ADAPTER: TypeAdapter[UserTurn | ScheduledWake | ChannelEvent] = TypeAdapter(
    InboundEvent
)


# =========================================================================== tools
class SideEffect(StrEnum):
    READ = "read"
    WRITE = "write"
    EXTERNAL_SEND = "external_send"


class ToolSpec(Frozen):
    """MCP-shaped tool description. ``to_mcp`` renders the MCP ``tools/list`` entry."""

    name: SnakeName
    description: str = Field(min_length=1, max_length=2000)
    input_schema: JsonObject
    output_schema: JsonObject
    side_effect: SideEffect
    timeout_seconds: float = Field(gt=0.0, le=300.0)
    apps: tuple[AppId, ...] = Field(min_length=1)

    @field_validator("input_schema", "output_schema")
    @classmethod
    def _object_schema(cls, schema: JsonObject) -> JsonObject:
        if schema.get("type") != "object":
            msg = 'tool schemas must be JSON Schema objects ({"type": "object", ...})'
            raise ValueError(msg)
        return schema

    def to_mcp(self) -> JsonObject:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
            "outputSchema": self.output_schema,
            "annotations": {
                "readOnlyHint": self.side_effect is SideEffect.READ,
                "destructiveHint": False,
                "openWorldHint": self.side_effect is SideEffect.EXTERNAL_SEND,
            },
        }


ToolHandler = Callable[[JsonObject], Awaitable[JsonValue]]


class Tool(Frozen):
    """A registered tool: its spec plus the async handler. The handler is never serialized."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    spec: ToolSpec
    handler: ToolHandler = Field(exclude=True)


class MCPServer(Frozen):
    """Descriptor of the registry as an MCP server: identity, transport, and tool list."""

    name: str = Field(min_length=1, max_length=100)
    version: str = Field(min_length=1, max_length=50)
    transport: Literal["stdio", "streamable-http"]
    tools: tuple[ToolSpec, ...]
    instructions: str | None = Field(default=None, max_length=4000)

    def tools_list_result(self) -> JsonObject:
        """The JSON body of an MCP ``tools/list`` response."""
        return {"tools": [t.to_mcp() for t in self.tools]}


class ToolCallRecord(Frozen):
    """Full record of one tool invocation. This is what ``TOOL_CALL`` citations resolve to."""

    tool_call_id: ToolCallId
    tool: SnakeName
    run_id: RunId
    subject_id: SubjectId
    idempotency_key: str = Field(min_length=1, max_length=300)
    input: JsonObject
    output: JsonValue | None
    status: ToolCallStatus
    error: ErrorText | None = None
    started_at: UtcDatetime
    finished_at: UtcDatetime


# =========================================================================== worker context
class WorkerContext(Frozen):
    """Everything a worker may use for one attempt at one plan step."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    run_id: RunId
    app_id: AppId
    subject_id: SubjectId
    plan_id: PlanId
    step: PlanStep
    attempt: int = Field(ge=1)
    prior_defects: tuple[Defect, ...] = ()
    tools: ToolRegistry
    llm: BaseChatModel
    clock: Clock
    token_budget: int = Field(gt=0)
    deadline: UtcDatetime


# =========================================================================== the six protocols
@runtime_checkable
class Worker(Protocol):
    """One bounded unit of domain reasoning for one subject.

    Responsibility: given a plan step, produce cited claims, proposed events and state changes,
    and escalation signals. A worker never writes memory, never sends to a channel, and never
    escalates on its own authority. It proposes; the skeleton disposes.

    Lifecycle: constructed once per app at startup and registered in the roster (each worker
    must have exactly one Verifier). ``run`` is called once per attempt; attempts after the first
    receive the verifier's defects in ``ctx.prior_defects``.

    Invariants: ``run`` is idempotent for a given ``(run_id, step_id, attempt)`` because
    LangGraph may replay a node on resume; only tools in ``required_tools`` are reachable through
    ``ctx.tools``; domain uncertainty is ``INSUFFICIENT_DATA``, never a guess.
    """

    @property
    def name(self) -> str: ...
    @property
    def app_id(self) -> str: ...
    @property
    def version(self) -> str: ...
    @property
    def description(self) -> str: ...
    @property
    def required_tools(self) -> Sequence[str]: ...

    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult:
        """Perform the step and return a result for verification."""
        ...


@runtime_checkable
class Verifier(Protocol):
    """Independent, adversarial check of one worker's results.

    Responsibility: decide PASS, FAIL (retry with defects), or ESCALATE (route to a human) for a
    ``WorkerResult`` before anything downstream sees it, re-querying tools rather than trusting
    the worker's records.

    Lifecycle: constructed at startup, bound to ``target_worker``. Called after every worker
    attempt; the skeleton allows at most ``max_retries`` re-runs before HITL.

    Invariants: fails closed (an internal error yields ESCALATE, never PASS); PASS carries no
    blocking defects; verifiers report defects and never rewrite results.
    """

    @property
    def name(self) -> str: ...
    @property
    def target_worker(self) -> str: ...
    @property
    def max_retries(self) -> int: ...

    async def verify(self, result: WorkerResult, state: SubjectState) -> Verification:
        """Check ``result`` against ``state`` and independent evidence."""
        ...


@runtime_checkable
class Channel(Protocol):
    """Adapter between one transport (SSE, WhatsApp, SMS, USSD) and the graph.

    Responsibility: render a token stream for the transport's limits (segments, menu depth)
    without changing content or dropping citations, and turn verified provider webhooks into
    typed ``InboundEvent``s.

    Lifecycle: one instance per transport per process. Webhook routes verify the provider
    signature and enqueue into the channel; consumers ``await receive()`` for the next event.

    Invariants: never sends unverified or uncited content (the aggregator guarantees input);
    ``send`` returns a receipt for the audit trail; signature verification happens before any
    parsing.
    """

    @property
    def channel_id(self) -> ChannelName: ...
    @property
    def supports_streaming(self) -> bool: ...

    async def send(self, stream: AsyncIterator[Token], *, recipient: Recipient) -> DeliveryReceipt:
        """Deliver the stream to ``recipient`` and return the provider receipt."""
        ...

    async def receive(self) -> InboundEvent:
        """Wait for and return the next verified inbound event."""
        ...


@runtime_checkable
class ToolRegistry(Protocol):
    """Single gateway between agents and the outside world, MCP-shaped.

    Responsibility: hold tool specs and handlers, validate inputs and outputs against their JSON
    schemas, record every call as a ``ToolCallRecord`` (so outputs can be cited), and expose the
    same tools as an MCP server.

    Lifecycle: built once at startup from the tool manifest; ``scoped`` returns a narrowed view
    per worker (``Worker.required_tools``).

    Invariants: a repeated ``idempotency_key`` returns the stored record without re-invoking the
    tool; schema violations are ERROR records, not exceptions; ``EXTERNAL_SEND`` tools refuse to
    run without an approved HITL decision.
    """

    async def get_tool(self, name: str) -> Tool:
        """Return the tool, or raise ToolNotFoundError / ToolNotPermittedError."""
        ...

    async def list_tools(self) -> list[ToolSpec]:
        """Specs of every tool visible through this registry view."""
        ...

    def scoped(self, allowed: Sequence[str]) -> ToolRegistry:
        """A view restricted to ``allowed`` tool names."""
        ...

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
        """Invoke a tool and return its recorded outcome."""
        ...

    async def get_record(self, tool_call_id: ToolCallId) -> ToolCallRecord | None:
        """Look up a recorded call (citation resolution)."""
        ...

    async def as_mcp_server(self) -> MCPServer:
        """Describe this registry as an MCP server."""
        ...


@runtime_checkable
class MemoryBackend(Protocol):
    """The persistent memory tiers for every subject: event log, derived state, episodic store.

    Responsibility: be the only read and write path to persistent memory, keeping the tiers
    separate. Working memory is LangGraph state and deliberately not part of this protocol.
    Spec: .kiro/specs/memory-tiers/requirements.md.

    Lifecycle: one instance per process, created by ``make_memory_backend`` and closed on
    shutdown. All methods are safe to call concurrently.

    Invariants: the event log is append-only (enforced in code and by database triggers); every
    derived-state change is journaled as an event in the same transaction, so derived state can
    always be recomputed from the log; every episodic memory points at an existing event of the
    same subject; no read ever returns another subject's data.
    """

    async def create_subject(
        self, subject: Subject, *, source: EventSource, audit: AuditTrail
    ) -> DerivedState:
        """Create a subject and its initial derived state (journaled as ``subject_created``)."""
        ...

    async def append_event(self, event: Event) -> EventId:
        """Append one domain event. Reserved journal event types are rejected."""
        ...

    async def get_event(self, event_id: EventId) -> StoredEvent | None:
        """Point lookup, used for citation resolution."""
        ...

    async def get_events(
        self,
        subject_id: SubjectId,
        since: datetime | None = None,
        *,
        event_types: Sequence[str] | None = None,
        limit: int = 500,
    ) -> list[StoredEvent]:
        """Events for one subject in ``seq`` order, optionally since a world time."""
        ...

    async def get_derived_state(self, subject_id: SubjectId) -> DerivedState:
        """Current derived state; raises SubjectNotFoundError."""
        ...

    async def update_derived_state(
        self, subject_id: SubjectId, mutation: StateMutation
    ) -> DerivedState:
        """Apply a mutation if ``expected_version`` matches; raises VersionConflictError."""
        ...

    async def recompute_derived_state(self, subject_id: SubjectId) -> DerivedState:
        """Rebuild derived state by replaying the journal; does not write."""
        ...

    async def write_episodic(self, memory: EpisodicMemory) -> MemoryId:
        """Embed and index a memory; its source event must exist for the same subject."""
        ...

    async def recall_episodic(
        self, query: str, subject_id: SubjectId, k: int = 8
    ) -> list[EpisodicMemory]:
        """Top-k memories for one subject by semantic similarity, best first."""
        ...

    async def load_subject(
        self, subject_id: SubjectId, *, recent: int = 50, recall_query: str | None = None
    ) -> SubjectState:
        """Assemble the SubjectState the graph's subject loader injects into a run."""
        ...


@runtime_checkable
class EscalationPolicy(Protocol):
    """Turns an incident into a decision: how urgent, who acts, by when, whether a human confirms.

    Responsibility: one policy per app, encoding that app's escalation table. Thresholds come
    from the knowledge base with citations, never from literals.

    Lifecycle: constructed at startup with its knowledge base; ``decide`` is called by the
    escalation handler for every incident.

    Invariants: pure and deterministic over ``(incident, state)``; monotonic (adding a signal
    never lowers the level); the decided level is at least every signal's ``floor``; EMERGENCY
    always carries an ungated user safety message.
    """

    @property
    def app_id(self) -> str: ...
    @property
    def version(self) -> str: ...

    def decide(self, incident: Incident, state: SubjectState) -> EscalationDecision:
        """Return the decision for ``incident``."""
        ...


# Resolve forward references used by WorkerContext (ToolRegistry is defined after it).
WorkerContext.model_rebuild()
