# Design: hitl-interrupts

# Spec: Human-in-the-Loop Interrupts

Status: Accepted (Phase 0). Implemented in `kinship/skeleton/nodes/hitl.py`.
Source: KINSHIP Master Architecture, section 4.2.9.
Mechanism: LangGraph `interrupt()` with resume via `Command(resume=HitlDecision)`.

## 1. Interrupt points

| Kind | Node | Raised when | Who decides | Options |
|---|---|---|---|---|
| `EscalationConfirmation` | `hitl_escalation_gate` | Any `EscalationDecision` with a third-party target at `ROUTINE` or higher | App A: the caregiver. App B: the CHW (or CHW supervisor if the CHW is the target). | `approve`, `edit_and_approve`, `change_level`, `reject_with_reason` |
| `TeachBackFailure` | inside `health_educator` branch | Two failed re-teaches on one topic | CHW | `re_educate_in_person`, `simplify_further`, `escalate_to_facility`, `mark_understood_with_note` |
| `VerificationExhausted` | `worker_branch` | Verifier returns `ESCALATE` or retries exhausted | App A: caregiver, with a plain explanation. App B: CHW supervisor. | `accept_with_note`, `discard_step`, `request_human_review` |
| `PlanApproval` (optional) | `plan_approval_gate` | Plan contains an `EXTERNAL_SEND` tool, or the user enabled "approve plans" | The requesting user | `approve`, `remove_steps`, `cancel` |
## 2. What is never gated

The user-facing safety message for `EMERGENCY` (and `URGENT` where the policy says so) is
delivered immediately, before and independent of any interrupt. A human confirming a sibling
or CHW notification must never delay "call your local emergency number now". This is tested.
## 4. Resume semantics

1. `interrupt(request.model_dump(mode="json"))` is the first statement of a dedicated gate node.
   LangGraph re-executes the whole node on resume, so no side effect may precede the interrupt in
   the same node.
2. The API endpoint `POST /v1/hitl/{request_id}/decision` authenticates the principal, validates
   that `option` is allowed and the principal has the right role for this subject, then calls
   `graph.ainvoke(Command(resume=decision), config={"configurable": {"thread_id": run_id}})`.
3. Decisions are idempotent by `request_id`: a second decision returns 409 with the first.
4. Every request and decision is an event (`hitl_requested`, `hitl_resolved`) and an audit row.
5. Edits (`edit_and_approve`) are re-verified by the same verifier before the action runs.
