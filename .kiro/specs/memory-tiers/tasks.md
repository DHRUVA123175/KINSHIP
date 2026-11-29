# Tasks: memory-tiers

# Spec: Memory Tiers

Status: Implemented (Phase 1) in `kinship/skeleton/memory/`. Migration: `alembic/versions/0001_initial.py`.
Source: KINSHIP Master Architecture, section 4.3 and 4.2.13; Phase 1 brief.
Contract: `MemoryBackend` in `skeleton-contract/requirements.md`, section 4. Implementation: `KinshipMemory`.

## 7. Acceptance criteria and where they are tested

1. Recompute equals current after a sequence of mutations (`test_derived_state.py`); reducer
   batching invariance and flag-set model are property-tested.
2. The hash chain verifies, and editing or dropping any event breaks it (`test_event_log.py`).
3. Concurrency: 20 concurrent appends stay gapless; 8 concurrent mutations at the same version
   yield exactly one success and seven `VersionConflictError`s.
4. Database UPDATE and DELETE on `events` fail; read sessions cannot write.
5. Isolation: recall and event reads never return another subject's data; cross-subject
   citations, causation, flag evidence, and episodic sources are rejected.
6. Semantic recall with the real model ranks the known-similar memory first (`test_episodic.py`).
