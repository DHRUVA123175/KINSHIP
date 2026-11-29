# Design: memory-tiers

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
## 4. Working memory

`WorkingMemory` (`kinship/skeleton/memory/working_memory.py`) is the LangGraph state schema:
`run_id`, `subject_id`, `current_event` (required), `plan`, `worker_results`, `verifications`,
`aggregated_output`, `citations`, `hitl_decisions`, `audit_spans`. Parallel writers use
reducers: worker results keep the highest attempt per step, citations deduplicate, the rest append.

It is checkpointed by the async saver after every superstep. Rules: no secrets or raw provider
payloads in state; large blobs (OCR images) by reference; completed-run checkpoints older than
30 days are pruned by a scheduled job; runs paused on a HITL interrupt are never pruned.
## 5. Episodic memory

- Embeddings: `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions), run locally through
  the ONNX build bundled with chromadb. No API call and no PyTorch dependency. Downloaded once by
  `make models`. A bounded LRU cache (`EMBEDDING_CACHE_SIZE`) avoids re-embedding repeated text.
- Store: `VectorStore` protocol with `ChromaVectorStore` (dev) and `PgVectorStore` (prod, HNSW
  cosine index). `VECTOR_BACKEND` selects one in `make_episodic_store`.
- Every query filters by `subject_id` inside the store (`where=` in chromadb, `WHERE` in SQL);
  results are re-checked as defense in depth.
- Writes go through `KinshipMemory.write_episodic`, which checks the source event. The
  outbox worker that embeds new events after commit lands with the memory writer (Phase 2).
- The store is disposable: `make db-reset` clears it and a rebuild regenerates it from the log.
## 6. Who reads which tier

| Reader | Event log | Derived | Working | Episodic |
|---|---|---|---|---|
| subject_loader (`load_subject`) | last 50 | yes | writes | top 8 |
| planner, workers | via state | via state | yes | via state |
| reflector / drift_engine | full window since last reflection (`get_event_timeline`) | yes | yes | yes |
| aggregator (citation resolution) | point lookups (`get_event`) | no | yes | no |
| memory_writer | appends | via mutations | reads | writes |
