# Design: skeleton-contract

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
## 2. Design rules for every protocol

1. Every protocol is `@runtime_checkable`. Read-only attributes are declared as properties, so
   implementations may use attributes or properties.
2. Every I/O method is `async def`. `EscalationPolicy.decide` is the one synchronous method:
   it is pure and deterministic by requirement, which also makes it directly property-testable.
3. Data crossing a seam is a Pydantic v2 model deriving from `Frozen`
   (`ConfigDict(frozen=True, extra="forbid")`). No bare dicts cross a seam; JSON payloads are
   typed `JsonObject` (`dict[str, JsonValue]`).
4. Identifiers are `NewType`s over `uuid.UUID` (`SubjectId`, `EventId`, `MemoryId`, `RunId`,
   `ToolCallId`), generated as UUIDv7 so they sort by creation time. `ClaimId` and `PlanId` are
   prefixed strings.
5. Times are `UtcDatetime`: aware datetimes normalized to UTC. Naive datetimes are rejected.
   Components take a `Clock` instead of reading the wall clock.
6. Failures raise `KinshipError` subclasses (`kinship/skeleton/errors.py`). Expected negative
   outcomes (verification failure, insufficient data, no escalation) are values.
7. Every user-facing statement is a `Claim` with at least one `Citation`
   (`.kiro/steering/citation-policy.md`).
