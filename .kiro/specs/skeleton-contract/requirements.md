# Requirements: skeleton-contract

# Spec: Skeleton Contract

Status: Implemented (Phase 1) in `kinship/skeleton/contracts.py`. Contracts are frozen from
Phase 1 onward: changing a protocol requires a change here first, a changelog entry, and a
matching change to every implementation.
Source: KINSHIP Master Architecture, sections 4.2.6, 4.2.7, 4.2.11, 4.3, 4.5; Phase 1 brief.

## 1. Purpose

KINSHIP is one skeleton that spawns two products. The skeleton owns the outer LangGraph graph,
the memory tiers, the tool registry, the channel adapters, and the audit trail. An app supplies
exactly: a worker roster, one verifier per worker, a persona, a knowledge base, an escalation
policy, and a choice of channels. The six protocols below are the only seams between the
skeleton and an app.

| Protocol | Implemented by | Consumed by | Reference implementation |
|---|---|---|---|
| `Worker` | apps (`kinship/apps/*/workers/`) | Executor node | `testing.ScriptedWorker` |
| `Verifier` | apps (`kinship/apps/*/verifiers/`) | Verifier stage of each worker branch | `testing.ScriptedVerifier` |
| `Channel` | skeleton (`kinship/skeleton/channels/`) | Inbound router, channel adapter node | `testing.QueueChannel` |
| `ToolRegistry` | skeleton (`kinship/skeleton/tools/`) | Workers, verifiers, MCP server | `testing.InMemoryToolRegistry` |
| `MemoryBackend` | skeleton (`kinship/skeleton/memory/`) | Subject loader, reflector, memory writer | `memory.KinshipMemory` (production) |
| `EscalationPolicy` | apps | Escalation handler node | `testing.MaxLevelEscalationPolicy` |

Reference implementations live in `kinship.skeleton.testing`. They satisfy every invariant
that does not need an external system and are used by tests and by the Phase 2 graph until
real implementations land.
## 3. Schemas

All defined in `kinship/skeleton/contracts.py`; validation rules are part of the contract.

| Schema | Key rules |
|---|---|
| `Citation` | `source` is event, tool_call, or document. Event and tool-call refs must be UUIDs; document refs must be `kb://<app>/<path>@<version>[#anchor]`. |
| `Claim` | `citations` has at least one entry. |
| `AuditTrail` | Required on every event and worker result. Holds run id, node, worker, tool-call traces, LLM exchanges (prompt and response truncated to 4,000 characters, idempotently), citations, start and finish time, errors. |
| `Event` / `StoredEvent` | `Event` is what callers append; the store adds gapless `seq`, `recorded_at`, `prev_hash`, `hash`. |
| `Subject` | No direct identifiers (names and numbers live in the contact directory). IANA timezone and BCP 47 locale validated. |
| `DerivedState` | `profile`, `baseline`, `current_plan`, `open_flags`, `last_reflected_at`, `version`, `computed_through`. |
| `StateMutation` | `expected_version`, one or more typed changes (`SetSection`, `MergeSection`, `OpenFlag`, `CloseFlag`, `MarkReflected`), reason, source, audit. |
| `EpisodicMemory` | Must name a `source_event_id`; `score` set only on recall. |
| `SubjectState` | Rejects data from more than one subject. |
| `Plan` / `PlanStep` | At most 8 steps, unique ids, all dependencies present, acyclic; `waves()` gives parallel groups. |
| `EscalationSignal` / `Incident` | Signal carries evidence, optional `rule_level`, and `assessed_level`; `floor` is their maximum. |
| `EscalationDecision` | `action` must agree with `level` (table below); EMERGENCY needs a user safety message; any third-party target requires HITL. |
| `WorkerContext` / `WorkerResult` | Context carries a scoped `ToolRegistry`, a LangChain `BaseChatModel`, a `Clock`, budget, deadline. NEEDS_ESCALATION requires a signal. |
| `Verification` | PASS has no blocking defects; FAIL lists defects. |
| `Token`, `Recipient`, `DeliveryReceipt` | CITATION tokens carry their citation. |
| `InboundEvent` | Discriminated union of `UserTurn`, `ScheduledWake`, `ChannelEvent` on `event_type`. |
| `ToolSpec`, `Tool`, `ToolCallRecord`, `MCPServer` | MCP-shaped. `ToolSpec.to_mcp()` renders a `tools/list` entry; `Tool.handler` is never serialized. |

### Escalation vocabulary

The ordered `EscalationLevel` (none < monitor < routine < urgent < emergency) is used for
monotonicity and thresholds. `EscalationAction` is what the system does:

| Level | Allowed action |
|---|---|
| EMERGENCY | `ESCALATE_EMERGENCY` |
| URGENT | `ESCALATE_HUMAN` |
| ROUTINE | `ESCALATE_HUMAN` or `INFORM_USER` |
| MONITOR | `WATCH_AND_WAIT` |
| NONE | `INFORM_USER` |
## 4. The six protocols

Docstrings in code state each protocol's responsibility, lifecycle, and invariants; a unit test
fails if any of the three is missing.

```python
@runtime_checkable
class Worker(Protocol):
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
    async def run(self, ctx: WorkerContext, state: SubjectState) -> WorkerResult: ...


@runtime_checkable
class Verifier(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def target_worker(self) -> str: ...
    @property
    def max_retries(self) -> int: ...
    async def verify(self, result: WorkerResult, state: SubjectState) -> Verification: ...


@runtime_checkable
class Channel(Protocol):
    @property
    def channel_id(self) -> ChannelName: ...
    @property
    def supports_streaming(self) -> bool: ...
    async def send(
        self, stream: AsyncIterator[Token], *, recipient: Recipient
    ) -> DeliveryReceipt: ...
    async def receive(self) -> InboundEvent: ...


@runtime_checkable
class ToolRegistry(Protocol):
    async def get_tool(self, name: str) -> Tool: ...
    async def list_tools(self) -> list[ToolSpec]: ...
    def scoped(self, allowed: Sequence[str]) -> ToolRegistry: ...
    async def call(
        self,
        name: str,
        arguments: JsonObject,
        *,
        run_id: RunId,
        subject_id: SubjectId,
        idempotency_key: str,
        hitl_request_id: str | None = None,
    ) -> ToolCallRecord: ...
    async def get_record(self, tool_call_id: ToolCallId) -> ToolCallRecord | None: ...
    async def as_mcp_server(self) -> MCPServer: ...


@runtime_checkable
class MemoryBackend(Protocol):
    async def create_subject(
        self, subject: Subject, *, source: EventSource, audit: AuditTrail
    ) -> DerivedState: ...
    async def append_event(self, event: Event) -> EventId: ...
    async def get_event(self, event_id: EventId) -> StoredEvent | None: ...
    async def get_events(
        self,
        subject_id: SubjectId,
        since: datetime | None = None,
        *,
        event_types: Sequence[str] | None = None,
        limit: int = 500,
    ) -> list[StoredEvent]: ...
    async def get_derived_state(self, subject_id: SubjectId) -> DerivedState: ...
    async def update_derived_state(
        self, subject_id: SubjectId, mutation: StateMutation
    ) -> DerivedState: ...
    async def recompute_derived_state(self, subject_id: SubjectId) -> DerivedState: ...
    async def write_episodic(self, memory: EpisodicMemory) -> MemoryId: ...
    async def recall_episodic(
        self, query: str, subject_id: SubjectId, k: int = 8
    ) -> list[EpisodicMemory]: ...
    async def load_subject(
        self, subject_id: SubjectId, *, recent: int = 50, recall_query: str | None = None
    ) -> SubjectState: ...


@runtime_checkable
class EscalationPolicy(Protocol):
    @property
    def app_id(self) -> str: ...
    @property
    def version(self) -> str: ...
    def decide(self, incident: Incident, state: SubjectState) -> EscalationDecision: ...
```

### Behavioural rules

- **Worker.** `run` is idempotent per `(run_id, step_id, attempt)`; only `required_tools` are
  reachable; on retry every prior defect is addressed or the result is `INSUFFICIENT_DATA`.
- **Verifier.** Fails closed (errors become ESCALATE); never rewrites results; one verifier per
  worker, enforced at startup (`RosterIncompleteError`).
- **Channel.** Webhook routes verify provider signatures, then enqueue; `receive` awaits the next
  verified event. `send` never drops citations and returns a receipt for the audit trail.
- **ToolRegistry.** Repeated idempotency keys return the stored record; schema violations are
  ERROR records; `EXTERNAL_SEND` tools require an approved HITL request id.
- **MemoryBackend.** Append-only log; journal event types (`subject_created`,
  `derived_state_mutated`) are reserved for the memory layer; every derived-state change is
  journaled in the same transaction; episodic memories must cite an existing event of the same
  subject and type; no read returns another subject's data. See `memory-tiers/requirements.md`.
- **EscalationPolicy.** Pure, deterministic, monotonic; decided level is at least every
  signal's `floor`; an LLM assessment can raise but never lower a rule level.
## 5. Errors

`KinshipError` and subclasses: `ConfigurationError`, `SubjectNotFoundError`,
`SubjectExistsError`, `VersionConflictError`, `InvalidMutationError`, `ReservedEventTypeError`,
`CitationUnresolvedError`, `CrossSubjectReferenceError`, `EpisodicSourceError`,
`AppendOnlyViolationError`, `ToolNotFoundError`, `ToolNotPermittedError`,
`HitlApprovalMissingError`, `InboundAuthError`, `RosterIncompleteError`,
`TokenBudgetExceededError`.
