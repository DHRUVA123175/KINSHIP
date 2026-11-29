# Tasks: skeleton-contract

# Spec: Skeleton Contract

Status: Implemented (Phase 1) in `kinship/skeleton/contracts.py`. Contracts are frozen from
Phase 1 onward: changing a protocol requires a change here first, a changelog entry, and a
matching change to every implementation.
Source: KINSHIP Master Architecture, sections 4.2.6, 4.2.7, 4.2.11, 4.3, 4.5; Phase 1 brief.

## 6. Acceptance (verified in Phase 1)

1. All six protocols import from `kinship.skeleton.contracts` and are runtime-checkable
   (`tests/unit/test_contracts.py`).
2. Each protocol has a concrete implementation that passes `isinstance`.
3. Every schema round-trips through JSON; validation rules above are tested.
4. `pyright` (strict mode) passes on the module.

## Changelog

- Phase 0: initial contract.
- Phase 1: reconciled with the Phase 1 brief.
  - `Worker` gains `app_id`; read-only members are properties.
  - `Channel` uses `channel_id` and `supports_streaming`; `receive()` is pull-based (webhooks
    enqueue). `send` keeps `recipient` and the `DeliveryReceipt` return from Phase 0, because a
    shared SMS channel cannot know the recipient otherwise and the audit trail needs the receipt.
  - `ToolRegistry` gains `get_tool` and `as_mcp_server`, and keeps `scoped`, `call`, and
    `get_record` (tool-call citations resolve through recorded calls).
  - `MemoryBackend` adopts the brief's method names (`append_event`, `get_events`,
    `get_derived_state`, `update_derived_state`, `write_episodic`, `recall_episodic`) and keeps
    `create_subject`, `get_event`, `recompute_derived_state`, and `load_subject`.
    Optimistic concurrency moved from event `seq` to derived-state `version`.
  - `EscalationPolicy.evaluate(signals)` became `decide(incident)`. `EscalationDecision` carries
    the brief's `EscalationAction` alongside the ordered `EscalationLevel`, with a validated mapping.
  - Identifiers changed from strings to UUIDs to match the UUID columns in the schema.
