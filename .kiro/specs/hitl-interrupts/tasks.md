# Tasks: hitl-interrupts

# Spec: Human-in-the-Loop Interrupts

Status: Accepted (Phase 0). Implemented in `kinship/skeleton/nodes/hitl.py`.
Source: KINSHIP Master Architecture, section 4.2.9.
Mechanism: LangGraph `interrupt()` with resume via `Command(resume=HitlDecision)`.

## 6. Acceptance criteria

1. Each interrupt kind survives a process restart between pause and resume (integration test).
2. The emergency safety message is delivered while the escalation confirmation is still pending.
3. An unauthorized principal cannot resume (403), and a stale or duplicate decision returns 409.
4. Expired requests run their fallback exactly once.
