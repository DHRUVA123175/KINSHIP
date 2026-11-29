import { describe, expect, it } from "vitest";

import type { TurnEvent } from "@/lib/sse";
import { emptyTurn, reduceTurn, stageStates, turnPhase, type TurnLive } from "@/lib/store";

const audit = (id: number, node: string): TurnEvent => ({
  id,
  type: "audit",
  data: { node, status: "ok", span_id: `${node}-1`, finished_at: "2026-01-01T00:00:00Z" },
});

function run(events: TurnEvent[]): TurnLive {
  return events.reduce((state, event, index) => reduceTurn(state, event, 1000 + index * 10), emptyTurn("t"));
}

describe("reduceTurn", () => {
  it("builds worker attempts, tool calls, verifications, citations, and tokens", () => {
    const state = run([
      audit(1, "planner"),
      { id: 2, type: "worker_start", data: { worker: "med_safety", step_id: "s1", attempt: 1 } },
      { id: 3, type: "tool_call", data: { tool_call_id: "c1", tool: "rxnorm_lookup", status: "ok", duration_ms: 12, worker: "med_safety" } },
      { id: 4, type: "worker_end", data: { worker: "med_safety", step_id: "s1", attempt: 1, status: "ok", claim_count: 2 } },
      { id: 5, type: "verification", data: { worker: "med_safety", step_id: "s1", attempt: 1, verifier: "v", verdict: "fail", defect_codes: ["CLAIM_UNCITED"] } },
      { id: 6, type: "worker_start", data: { worker: "med_safety", step_id: "s1", attempt: 2 } },
      { id: 7, type: "verification", data: { worker: "med_safety", step_id: "s1", attempt: 2, verifier: "v", verdict: "pass", defect_codes: [] } },
      { id: 8, type: "citation", data: { code: "K871", source: "event", ref: "e1" } },
      { id: 9, type: "citation", data: { code: "K871", source: "event", ref: "e1" } },
      { id: 10, type: "token", data: { kind: "text", text: "Synthetic claim " } },
      { id: 11, type: "token", data: { kind: "citation", text: "K871", citation_ref: "e1", claim_id: "c" } },
    ]);
    const worker = state.workers.med_safety;
    expect(worker?.attempts.map((a) => a.verification?.verdict)).toEqual(["fail", "pass"]);
    expect(worker?.attempts[0]?.toolCalls.map((c) => c.tool)).toEqual(["rxnorm_lookup"]);
    expect(worker?.attempts[0]?.claimCount).toBe(2);
    expect(state.citations).toHaveLength(1);
    expect(state.tokens).toEqual([
      { kind: "text", text: "Synthetic claim " },
      { kind: "citation", code: "K871", ref: "e1", claimId: "c" },
    ]);
    expect(state.lastEventId).toBe(11);
  });

  it("applies each event once", () => {
    const once = run([audit(1, "planner")]);
    const twice = reduceTurn(once, audit(1, "planner"), 2000);
    expect(twice).toBe(once);
  });

  it("pauses, then resumes on hitl_resume and completes", () => {
    let state = run([
      audit(1, "citation_builder"),
      {
        id: 2,
        type: "hitl_pause",
        data: { decision_id: "d1", kind: "PlanApproval", request_id: "r", options: ["approve", "reject"], summary: "s", evidence: [] },
      },
      { id: 3, type: "done", data: { status: "paused", decision_id: "d1" } },
    ]);
    expect(turnPhase(state)).toBe("paused");
    expect(stageStates(state).review).toBe("waiting");
    state = reduceTurn(state, { id: 4, type: "hitl_resume", data: { decision_id: "d1", option: "approve", decided_by: "u" } }, 5000);
    expect(state.hitl).toBeNull();
    expect(turnPhase(state)).toBe("running");
    state = reduceTurn(state, audit(5, "channel_adapter"), 5010);
    state = reduceTurn(state, { id: 6, type: "done", data: { status: "completed", response_text: "ok" } }, 5020);
    expect(turnPhase(state)).toBe("completed");
    expect(stageStates(state).review).toBe("done");
  });

  it("marks skipped stages and the active stage", () => {
    const state = run([audit(1, "inbound_event_router"), audit(2, "subject_loader"), audit(3, "intent_classifier"), audit(4, "reflector"), audit(5, "aggregator")]);
    const stages = stageStates(state);
    expect(stages.plan).toBe("done");
    expect(stages.work).toBe("skipped");
    expect(stages.cite).toBe("active");
    expect(stages.deliver).toBe("pending");
  });

  it("accepts a replayed done even when ids restart", () => {
    const state = run([audit(10, "planner")]);
    const next = reduceTurn(state, { id: 1, type: "done", data: { status: "completed", replayed: true } }, 9000);
    expect(turnPhase(next)).toBe("completed");
  });
});

describe("hitl evidence", () => {
  it("drops repeated citations", () => {
    const evidence = [
      { source: "event" as const, ref: "e1", retrieved_at: "2026-01-01T00:00:00Z" },
      { source: "event" as const, ref: "e1", retrieved_at: "2026-01-01T00:00:01Z" },
      { source: "document" as const, ref: "kb://a/x@1", retrieved_at: "2026-01-01T00:00:00Z" },
    ];
    const state = reduceTurn(
      emptyTurn("t"),
      { id: 1, type: "hitl_pause", data: { decision_id: "d", kind: "PlanApproval", request_id: "r", options: ["approve"], summary: "", evidence } },
      1,
    );
    expect(state.hitl?.evidence.map((c) => c.ref)).toEqual(["e1", "kb://a/x@1"]);
  });
});
