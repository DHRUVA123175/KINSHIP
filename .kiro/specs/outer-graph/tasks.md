# Tasks: outer-graph

# Spec: Outer Graph

Status: Accepted (Phase 0). Implemented in `kinship/skeleton/graph.py` and `kinship/skeleton/nodes/`.
Source: KINSHIP Master Architecture, section 4.1 (topology) and 4.2 (node specs), 4.4 (wake-ups).
Depends on: `skeleton-contract/requirements.md`, `memory-tiers/requirements.md`, `hitl-interrupts/requirements.md`, `verifier-policies/requirements.md`.

## 8. Acceptance criteria

1. `build_graph` compiles for both apps with an `AsyncSqliteSaver`; `graph.get_graph().draw_mermaid()`
   output is committed to `docs/` and matches section 4.
2. An integration test drives each stimulus type end-to-end and asserts the node visit order.
3. A test pauses at each interrupt, restarts the process, and resumes from the checkpoint.
4. A red flag in an inbound SMS reaches `escalation_handler` with the LLM gateway forced to fail.
