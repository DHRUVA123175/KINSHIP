# Spec: Memory Tiers

Status: Accepted (Phase 0). Implemented in `kinship/skeleton/memory/`.
Source: KINSHIP Master Architecture, section 4.3 and 4.2.13.
Contract: `MemoryBackend` in `skeleton-contract.md`, section 8.

## 1. The four tiers

| Tier | Purpose | Dev storage | Prod storage | Mutability | Lifetime |
|---|---|---|---|---|---|
| Event log | Time-stamped facts. The source of truth. | SQLite `events` | Postgres `events` | Append-only | Forever (retention policy per jurisdiction) |
| Derived state | Current care plan, meds, baselines, open flags, drift profile | SQLite tables | Postgres tables | Recomputed from events | Rebuildable at any time |
| Working memory | Plan in flight, current turn, intermediate results | LangGraph `KinshipState` + checkpointer | same, `AsyncPostgresSaver` | Per run | Until run completes, then pruned after 30 days |
| Episodic memory | Semantic recall over past events | chromadb (`./chromadb_local`) | pgvector | Derived from events | Rebuildable from the event log |

The tiers never collapse. In particular:

- Derived state is never written directly by a worker or node. It is a pure function of the event log:
  `derive(events[1..n]) == load_derived()` must hold at every commit (property-tested).
- Working memory is never persisted as a fact. If something in working memory matters later, it
  becomes an event.
- The vector store never holds facts the event log does not. Every embedding row points to a
  `source_event_id`; recall results are cited through that event, not through the vector row.

## 2. Event log

### 2.1 Table `events`

| Column | Type | Notes |
|---|---|---|
| `event_id` | TEXT (UUIDv7) PK | time-ordered |
| `subject_id` | TEXT FK `subjects` | indexed with `seq` |
| `seq` | INTEGER | gapless per subject; UNIQUE(`subject_id`, `seq`) |
| `kind` | TEXT | registered `EventKind` |
| `schema_version` | INTEGER | per kind, for upcasting |
| `payload` | JSON | validated against the kind's Pydantic model |
| `citations` | JSON | list of `Citation` |
| `actor` | TEXT | `user:<id>`, `worker:<name>@<version>`, `system:<node>`, `hook:<name>` |
| `occurred_at` | TIMESTAMPTZ | when it happened in the world |
| `recorded_at` | TIMESTAMPTZ | when KINSHIP learned it |
| `causation_id` | TEXT NULL | event that caused this one |
| `correlation_id` | TEXT | `run_id` |
| `prev_hash`, `hash` | TEXT | `hash = sha256(prev_hash || canonical_json(row without hash))` |

Append-only is enforced twice: the repository exposes no update or delete, and Postgres has a
`BEFORE UPDATE OR DELETE` trigger that raises. SQLite uses an equivalent trigger.

### 2.2 Event kinds (initial registry)

Shared: `subject_created`, `user_turn_received`, `plan_created`, `worker_result_accepted`,
`verification_recorded`, `escalation_decided`, `hitl_requested`, `hitl_resolved`,
`message_delivered`, `reflection_recorded`, `flag_opened`, `flag_closed`, `correction`,
`run_completed`.

App A: `medication_added`, `medication_changed`, `medication_stopped`, `symptom_reported`,
`vital_recorded`, `appointment_scheduled`, `appointment_completed`, `benefit_deadline_tracked`,
`family_update_sent`.

App B: `discharge_recorded`, `discharge_parsed`, `education_delivered`, `teach_back_scored`,
`checkin_sent`, `checkin_reply_received`, `dose_reported`, `danger_sign_reported`, `chw_visit_completed`.

Adding a kind requires a Pydantic payload model, a reducer case in `derive()`, and a migration
only if derived tables change.

### 2.3 Corrections

Users make mistakes ("it was 20 mg, not 200"). The fix is a `correction` event with
`causation_id` pointing at the wrong event and a payload holding the corrected fields. `derive()`
applies corrections in order. The original stays visible in the audit view.

## 3. Derived state

Tables: `care_plans`, `medications`, `baselines`, `flags`, `drift_profiles`, `reflections`,
`teach_back_results`, each with `subject_id` and `computed_through_seq`.

Update pattern:

1. `MemoryBackend.append` writes events and, in the same transaction, applies the incremental
   reducer `apply(derived, event) -> derived` for each new event.
2. `recompute_derived` replays the full log through the same reducer from an empty state. A nightly
   job recomputes a sample of subjects and compares; any mismatch pages on-call and the full
   recompute wins.
3. Reducers are pure, synchronous, and total over all registered kinds. Unknown kinds raise.

Key shapes (Pydantic, frozen):

```python
class MedicationEntry(Frozen):
    rxcui: str | None
    display_name: str
    dose: str
    frequency: str
    prescriber: str | None
    started_at: datetime
    source_event_id: EventId


class Baseline(Frozen):
    metric: str  # "weight_kg", "systolic_bp", "pain_score", ...
    window_days: int
    median: float
    mad: float  # median absolute deviation
    n: int
    computed_at: datetime


class Flag(Frozen):
    flag_id: str
    code: str
    opened_at: datetime
    opened_by_event_id: EventId
    level: EscalationLevel
    sla: timedelta  # open-duration budget before re-escalation
```

## 4. Working memory

`KinshipState` (see `outer-graph.md`, section 3) checkpointed by the async saver after every
superstep. Rules: no secrets or raw provider payloads in state (they would be checkpointed);
large blobs (OCR images) are stored by reference; checkpoints older than 30 days for completed
runs are pruned by a scheduled job. Runs paused on a HITL interrupt are never pruned.

## 5. Episodic memory

- Each event with user-meaningful text (`user_turn_received`, `symptom_reported`,
  `checkin_reply_received`, `reflection_recorded`, `chw_visit_completed`) is embedded after
  commit by an outbox worker. Embedding failures retry with backoff and never block the turn.
- Collection per app; every row carries `subject_id`, `source_event_id`, `kind`, `occurred_at`.
- Queries always pass `where={"subject_id": ...}` (chromadb) or `WHERE subject_id = $1` (pgvector).
- The store is disposable: `make db-reset` and a rebuild script regenerate it from the log.

## 6. Who reads which tier

| Reader | Event log | Derived | Working | Episodic |
|---|---|---|---|---|
| subject_loader | last 50 | yes | writes | top 8 |
| planner, workers | via state | via state | yes | via state |
| reflector / drift_engine | full window since last reflection | yes | yes | yes |
| aggregator (citation resolution) | point lookups | no | yes | no |
| memory_writer | appends | via append | reads | enqueues |

## 7. Acceptance criteria

1. Property test: for any generated event sequence, incremental derived state equals full replay.
2. Property test: the hash chain verifies for any sequence, and any single-byte change breaks it.
3. Concurrency test: two concurrent appends with the same `expected_last_seq` yield one success
   and one `ConcurrentAppendError`; `seq` stays gapless.
4. Isolation test: recall for subject X never returns subject Y's memories, across 1,000 random queries.
