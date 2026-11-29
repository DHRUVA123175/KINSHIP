# Design: outer-graph

# Spec: Outer Graph

Status: Accepted (Phase 0). Implemented in `kinship/skeleton/graph.py` and `kinship/skeleton/nodes/`.
Source: KINSHIP Master Architecture, section 4.1 (topology) and 4.2 (node specs), 4.4 (wake-ups).
Depends on: `skeleton-contract/requirements.md`, `memory-tiers/requirements.md`, `hitl-interrupts/requirements.md`, `verifier-policies/requirements.md`.

## 1. Purpose

One `StateGraph` serves both apps. `build_graph(app: AppBundle, *, checkpointer: BaseCheckpointSaver)`
returns a compiled graph; the only app-specific input is the `AppBundle` (roster, verifiers,
persona, knowledge, escalation policy, enabled channels). Every inbound stimulus, whether a
user turn, a scheduled wake-up, or a channel webhook, enters through the same router and leaves
through the same audit and memory writer.
## 2. Runtime invariants

1. Checkpointer is async: `AsyncSqliteSaver` in dev, `AsyncPostgresSaver` in prod. Constructing
   the graph with a sync saver raises at startup. The sync `SqliteSaver` deadlocks
   `graph.astream()` and is banned (enforced by a unit test that inspects the saver type).
2. `thread_id = subject_id`. Every subject's graph state is isolated to one LangGraph thread, so
   a subject's turn history and checkpointed HITL state cannot leak into another subject.
3. Per-subject write serialization happens at the memory layer (`expected_last_seq`), not by
   locking the graph.
4. All node functions are `async def node(state: KinshipState, config: RunnableConfig) -> dict[str, object]`
   returning partial state updates. No node mutates state in place.
5. Every node is wrapped by `audited_node(...)`, which binds `run_id`, `subject_id`, `app_id`,
   `node` into the structlog context and opens an OpenTelemetry span exported to Langfuse.
