# Requirements: memory-tiers

# Spec: Memory Tiers

Status: Implemented (Phase 1) in `kinship/skeleton/memory/`. Migration: `alembic/versions/0001_initial.py`.
Source: KINSHIP Master Architecture, section 4.3 and 4.2.13; Phase 1 brief.
Contract: `MemoryBackend` in `skeleton-contract/requirements.md`, section 4. Implementation: `KinshipMemory`.

## 1. The four tiers

| Tier | Purpose | Dev storage | Prod storage | Mutability | Lifetime |
|---|---|---|---|---|---|
| Event log | Time-stamped facts. The source of truth. | SQLite `events` | Postgres `events` | Append-only | Forever (retention policy per jurisdiction) |
| Derived state | Profile, baseline, current plan, open flags, last reflection | SQLite `subjects` | Postgres `subjects` | Changed only by journaled mutations | Rebuildable at any time |
| Working memory | Plan in flight, current turn, intermediate results | LangGraph state (`WorkingMemory`) + `AsyncSqliteSaver` | same, `AsyncPostgresSaver` | Per run | Until run completes, then pruned after 30 days |
| Episodic memory | Semantic recall over past events | chromadb (`./chromadb_local`) | pgvector `episodic_memories` | Derived from events | Rebuildable from the event log |

The tiers never collapse. In particular:

- Derived state changes only through `update_derived_state`, which journals a
  `derived_state_mutated` event in the same transaction. Replaying `subject_created` plus the
  journal through the pure reducer reproduces the current state:
  `recompute_derived_state(s) == get_derived_state(s)` at every commit (tested).
- Working memory is never persisted as a fact. If something in working memory matters later, it
  becomes an event.
- The vector store never holds facts the event log does not. Every memory names a
  `source_event_id` that must exist for the same subject and event type; recall results are
  cited through that event, not through the vector row.
## 2. Event log

### 2.1 Table `events`

| Column | Type | Notes |
|---|---|---|
| `id` | UUID (v7) PK | time-ordered |
| `subject_id` | UUID FK `subjects` | |
| `seq` | INTEGER | gapless per subject; UNIQUE(`subject_id`, `seq`) |
| `timestamp` | TIMESTAMPTZ | when it happened in the world |
| `recorded_at` | TIMESTAMPTZ | when KINSHIP learned it |
| `event_type` | TEXT | snake_case |
| `payload` | JSON (JSONB on Postgres) | event data |
| `source` | TEXT | `user:<id>`, `worker:<name>@<version>`, `tool:<name>`, `channel:<name>`, `system:<node>`, `hook:<name>` |
| `audit` | JSON (JSONB) | `AuditTrail`: run id, node, worker, tool calls, LLM prompts and responses (truncated), citations, timing, errors |
| `citations` | JSON (JSONB) | list of `Citation` |
| `causation_id` | UUID NULL | event that caused this one (same subject) |
| `correlation_id` | UUID NULL | `run_id` |
| `prev_hash`, `hash` | TEXT | `hash = sha256(canonical JSON of the stored event without hash)`; the JSON includes `prev_hash` |

Indexes: (`subject_id`, `timestamp`), (`subject_id`, `event_type`), `correlation_id`.

Append-only is enforced three times: `EventLog` has no update or delete path; triggers reject
UPDATE and DELETE (SQLite `RAISE(ABORT)`, Postgres trigger function, plus a TRUNCATE trigger);
on Postgres UPDATE, DELETE, TRUNCATE are revoked from PUBLIC and the API role is granted only
SELECT and INSERT. `audit_log` gets the same treatment.

Appends for one subject serialize on the subject row (Postgres `SELECT ... FOR UPDATE`, SQLite
`BEGIN IMMEDIATE`), so `seq` stays gapless and the hash chain linear under concurrency.

On append, every EVENT citation and the `causation_id` must resolve to an existing event of the
same subject (`CitationUnresolvedError`, `CrossSubjectReferenceError`).

### 2.2 Event types

Journal (reserved for the memory layer; `append_event` rejects them):
`subject_created`, `derived_state_mutated`.

Shared: `user_turn_received`, `plan_created`, `worker_result_accepted`,
`verification_recorded`, `escalation_decided`, `hitl_requested`, `hitl_resolved`,
`message_delivered`, `reflection_recorded`, `correction`, `run_completed`.

App A: `medication_added`, `medication_changed`, `medication_stopped`, `symptom_reported`,
`vital_recorded`, `appointment_scheduled`, `appointment_completed`, `benefit_deadline_tracked`,
`family_update_sent`.

App B: `discharge_recorded`, `discharge_parsed`, `education_delivered`, `teach_back_scored`,
`checkin_sent`, `checkin_reply_received`, `dose_reported`, `danger_sign_reported`, `chw_visit_completed`.

Flags are opened and closed through derived-state mutations (`OpenFlag`, `CloseFlag`), so the
journal records them; there are no separate flag event types.

### 2.3 Corrections

Users make mistakes ("it was 20 mg, not 200"). The fix is a `correction` event with
`causation_id` pointing at the wrong event and a payload holding the corrected fields, followed
by the derived-state mutation that applies it. The original stays visible in the audit view.
## 3. Derived state

### 3.1 Table `subjects`

`id`, `app_id`, `timezone`, `locale`, `created_at`, `profile`, `baseline`, `current_plan`,
`open_flags` (JSON), `last_reflected_at`, `version`, `computed_through` (the journal event that
produced this version), `updated_at`.

`reflections` and `teach_back_results` are derived indexes over `reflection_recorded` and
`teach_back_scored` events, populated in Phases 4 and 5.

### 3.2 Update pattern

1. `update_derived_state(subject_id, mutation)` locks the subject row and checks
   `mutation.expected_version == version` (`VersionConflictError` otherwise).
2. The pure reducer `apply_mutation(state, changes)` produces the next state, version + 1. It
   raises `InvalidMutationError` for impossible changes (closing a flag that is not open,
   moving `last_reflected_at` backwards). Nothing is written in that case.
3. A `derived_state_mutated` event carrying the mutation is appended, then the row is updated,
   in one transaction. Opened flags put their evidence in the event's citations, so the event
   log checks the evidence belongs to the subject.
4. `mutate_state(subject_id, build)` wraps this in a read-modify-write loop with bounded
   retries on version conflicts.
5. `recompute_derived_state` replays the journal through the same reducer. A nightly job
   compares a sample of subjects; any mismatch pages on-call and the replay wins.

Change types: `SetSection` and `MergeSection` (for `profile`, `baseline`, `current_plan`),
`OpenFlag` (opens or refreshes by `flag_id`), `CloseFlag`, `MarkReflected`.
