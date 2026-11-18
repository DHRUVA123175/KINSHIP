# Spec: Outer Graph

Status: Accepted (Phase 0). Implemented in `kinship/skeleton/graph.py` and `kinship/skeleton/nodes/`.
Source: KINSHIP Master Architecture, section 4.1 (topology) and 4.2 (node specs), 4.4 (wake-ups).
Depends on: `skeleton-contract.md`, `memory-tiers.md`, `hitl-interrupts.md`, `verifier-policies.md`.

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
2. `thread_id = run_id`. Each stimulus is its own run, so a run paused at a HITL gate never
   blocks new inbound events for the same subject (a second red-flag SMS must still be triaged
   while the first escalation awaits confirmation).
3. Per-subject write serialization happens at the memory layer (`expected_last_seq`), not by
   locking the graph.
4. All node functions are `async def node(state: KinshipState, config: RunnableConfig) -> dict[str, object]`
   returning partial state updates. No node mutates state in place.
5. Every node is wrapped by `audited_node(...)`, which binds `run_id`, `subject_id`, `app_id`,
   `node` into the structlog context and opens an OpenTelemetry span exported to Langfuse.

## 3. Working memory: graph state

```python
class KinshipState(TypedDict):
    # identity (set once by the router)
    run_id: RunId
    app_id: AppId
    subject_id: SubjectId
    inbound: InboundEvent
    # loaded context (set by subject_loader, read-only afterwards)
    subject: SubjectState
    # routing
    intent: Literal["plan", "reflect", "escalate"]
    # plan-and-execute
    plan: Plan | None
    results: Annotated[dict[str, VerifiedResult], merge_results]  # keyed by step_id
    pending_steps: list[str]
    # reflection
    drift: DriftReport | None
    # escalation and HITL
    escalation_signals: Annotated[list[EscalationSignal], operator.add]
    escalation: EscalationDecision | None
    hitl_requests: Annotated[list[HitlRequest], operator.add]
    hitl_decisions: Annotated[list[HitlDecision], operator.add]
    # output
    response: CitedResponse | None
    deliveries: Annotated[list[DeliveryReceipt], operator.add]
    # audit
    audit: Annotated[list[AuditRecord], operator.add]
```

`merge_results` rejects a second write to the same `step_id` unless its `attempt` is higher,
which makes parallel fan-in deterministic.

## 4. Topology

```
START
  -> inbound_event_router
       -> turn_intake        (event_type == "user_turn")
       -> scheduled_wake     (event_type == "scheduled_wake")
       -> channel_event      (event_type == "channel_event")
  -> subject_loader
  -> intent_classifier
       -> planner            (intent == "plan")
       -> reflector          (intent == "reflect")
       -> escalation_handler (intent == "escalate")

planner  -> plan_approval_gate -> executor
executor -> Send("worker_branch", step) for every ready step    (parallel fan-out)
worker_branch: run_worker -> verify -> {pass: done | fail: run_worker (retry) | escalate/exhausted: hitl}
worker_branch -> executor                                        (fan-in; loop until plan complete)
executor -> escalation_handler (any VerifiedResult carried escalation_signals)
executor -> aggregator         (plan complete, no signals)

reflector -> drift_engine
drift_engine -> aggregator          (route == "surface")
drift_engine -> planner             (route == "act": drift becomes plan goals)
drift_engine -> escalation_handler  (route == "escalate")

escalation_handler -> escalation_verifier -> hitl_escalation_gate -> aggregator
aggregator (citation builder) -> hitl_gate? -> channel_adapter
channel_adapter -> audit_emitter -> memory_writer -> END
```

### 4.1 Conditional edges

| From | Router function | Targets |
|---|---|---|
| `inbound_event_router` | `route_by_event_type` | `turn_intake`, `scheduled_wake`, `channel_event` |
| `intent_classifier` | `route_by_intent` | `planner`, `reflector`, `escalation_handler` |
| `executor` | `dispatch_ready_steps` | list of `Send("worker_branch", ...)`, or `escalation_handler`, or `aggregator` |
| `worker_branch.verify` | `route_verdict` | `run_worker`, `done`, `hitl_verification_exhausted` |
| `drift_engine` | `route_drift` | `aggregator`, `planner`, `escalation_handler` |
| `aggregator` | `route_output` | `hitl_gate`, `channel_adapter` |

Router functions are pure, synchronous, and unit-tested exhaustively over their input enums.

## 5. Node responsibilities

**inbound_event_router.** Validates the `InboundEvent`, assigns `run_id` (UUIDv7), and drops
duplicates by `idempotency_key` (returns the prior run's output instead of re-running).

**turn_intake / scheduled_wake / channel_event.** Normalize the three stimulus types into one
shape. `channel_event` runs the deterministic red-flag pre-screen (keyword and code match against
the app knowledge base) before any LLM call, so a red flag is never lost to a model outage.

**subject_loader.** Calls `MemoryBackend.load_subject`: derived state, last 50 events, and the top-8
episodic recalls for the inbound text. Sets `subject`. Fails closed: if memory is unavailable the
run stops with a user-safe "we could not load your records" message and an incident log.

**intent_classifier.** Deterministic rules first: any pre-screen red flag means `escalate`, any
`scheduled_wake` with a reflection `wake_kind` means `reflect`. Only remaining turns go to an LLM
classifier (temperature 0, structured output). The LLM cannot choose `plan` when a rule chose
`escalate`.

**planner.** Produces a `Plan`: a DAG of `PlanStep(step_id, worker, goal, inputs, depends_on)`.
The plan is validated (acyclic, every worker in roster, every dependency present, at most 8
steps) and persisted as a `plan_created` event so it can be replayed and reviewed.

**plan_approval_gate.** Optional HITL interrupt (`PlanApproval`) when any step has an
`EXTERNAL_SEND` tool or the app policy demands approval. See `hitl-interrupts.md`.

**executor.** Computes ready steps (dependencies all `PASS`) and fans them out with `Send`. Each
fan-out is one LangGraph superstep, so every wave is checkpointed. Independent steps run in
parallel; dependent steps wait.

**worker_branch.** A subgraph per step: `run_worker` builds the `WorkerContext` (scoped tools,
budget, deadline), calls `Worker.run`, then `verify` calls the matching `Verifier`. `FAIL` retries
with defects up to `max_retries`; exhaustion or `ESCALATE` raises the `VerificationExhausted`
interrupt. This is the per-worker verifier-critic layer from section 4.2.7.

**reflector / drift_engine.** See `reflector-drift-detection.md`.

**escalation_handler.** Collects all `escalation_signals`, calls `EscalationPolicy.evaluate`.
If `user_safety_message` is set, it is queued for immediate delivery and bypasses every gate.

**escalation_verifier.** Fired by the `pre-escalation-verify` hook. Re-derives the decision from the
cited evidence with a separate prompt. Disagreement upward is accepted; disagreement downward
goes to HITL with both views.

**hitl_escalation_gate / hitl_gate.** `interrupt()` points. See `hitl-interrupts.md`.

**aggregator.** Merges verified claims into a `CitedResponse`, deduplicates citations, resolves
every citation against the event log, tool-call records, and knowledge base, then renders in the
app persona at the subject's locale and literacy level. An unresolved citation drops the claim
and records a `CITATION_UNRESOLVED` defect; it never ships uncited text.

**channel_adapter.** Streams `Token`s to the selected `Channel` and collects `DeliveryReceipt`s.
Web uses SSE via `graph.astream(stream_mode=["messages", "custom", "updates"])`.

**audit_emitter.** Writes one `audit_log` row per node execution, tool call, HITL decision, and
delivery, with span ids linking to Langfuse.

**memory_writer.** Appends all accepted `EventDraft`s plus `run_completed` in a single
`MemoryBackend.append` call. On `ConcurrentAppendError` it reloads and retries up to 3 times;
drafts are designed to commute.

## 6. Streaming

`graph.astream(..., stream_mode=["updates", "messages", "custom"], subgraphs=True)`. Nodes emit
progress through `get_stream_writer()` as `Token(kind=STATUS)`. The API maps the stream to SSE
events `status`, `token`, `citation`, `hitl_required`, `done`.

## 7. Hook manifest schema (scheduled and event-driven wake-ups)

Files in `.kiro/hooks/*.hook.yml` declare the stimuli that start runs or fire graph-internal checks.
The scheduler (APScheduler, async) and webhook routes load and validate them at startup with a
Pydantic model; an invalid manifest prevents startup.

```yaml
schema_version: 1                       # required, integer
name: <kebab-case, equals file stem>    # required
description: <text>                     # required
enabled: true                           # required
trigger:                                # required, one of four types
  type: cron | relative | event | lifecycle
  # cron:      cron: "<5-field>", timezone: subject | <IANA>, jitter_seconds, misfire_grace_seconds
  # relative:  anchor_event: <event kind>, offset: <ISO 8601 duration>, at_local_time: "HH:MM"
  # relative:  optional anchor_time_field (payload field to offset from instead of occurred_at)
  # event:     source: <provider>, route: <HTTP path>, event: <name>, auth: {scheme, reject_status}
  # lifecycle: before: <node>, when: <expression over state>, blocking: true | false
target:                                 # required
  app: a_family_caregiver | b_post_discharge | "*"   # "*" only for lifecycle hooks
  node: <outer-graph node name>
  route_hint: plan | reflect | escalate | null
selector: {...}                         # which subjects a cron/relative/event hook resolves to
payload: {...}                          # template; {placeholders} resolved at fire time
guards: [...]                           # list of {reason, when, action?}; a true `when` cancels firing
exemptions: [...]                       # optional; state that the hook must never hold back
idempotency_key: "<template>"           # required; duplicates are dropped by the router
observability: {log_event: <name>}
```

## 8. Acceptance criteria

1. `build_graph` compiles for both apps with an `AsyncSqliteSaver`; `graph.get_graph().draw_mermaid()`
   output is committed to `docs/` and matches section 4.
2. An integration test drives each stimulus type end-to-end and asserts the node visit order.
3. A test pauses at each interrupt, restarts the process, and resumes from the checkpoint.
4. A red flag in an inbound SMS reaches `escalation_handler` with the LLM gateway forced to fail.
