import { describe, expect, it } from "vitest";

import type { Reflection, StoredEvent } from "@/lib/api";
import { citationCode, parseDocumentRef, splitReferenceCodes } from "@/lib/citations";
import { parseReflection, trendSeries } from "@/lib/reflections";
import { readTurnDetail } from "@/lib/turn-audit";

describe("citationCode", () => {
  it("matches the backend reference codes", () => {
    // Values observed from kinship/skeleton/nodes/citation_builder.py citation_code.
    expect(citationCode("01a20db8-2304-7a2c-8119-40754b91655b")).toBe("K871");
    expect(citationCode("kb://a_family_caregiver/benefits/phase3@1#part-a")).toBe("K18A");
    expect(citationCode("kb://a_family_caregiver/benefits/phase3@1#va")).toBe("K01C");
  });

  it("parses document refs and splits reference codes", () => {
    expect(parseDocumentRef("kb://b_post_discharge/danger_signs@2#fever")).toEqual({
      appId: "b_post_discharge",
      path: "danger_signs",
      version: "2",
      anchor: "fever",
    });
    expect(parseDocumentRef("https://example.test")).toBeNull();
    expect(splitReferenceCodes("A [K871][K18A]\nB")).toEqual([
      { kind: "text", text: "A " },
      { kind: "code", code: "K871" },
      { kind: "code", code: "K18A" },
      { kind: "text", text: "\nB" },
    ]);
  });
});

const citation = { source: "event" as const, ref: "01900000-0000-7000-8000-000000000001", retrieved_at: "2026-01-01T00:00:00Z" };

function reflection(windowEnd: string, z: number | null): Reflection {
  return {
    reflection_id: `01900000-0000-7000-8000-00000000000${windowEnd.slice(9, 10)}`,
    subject_id: "01900000-0000-7000-8000-000000000009",
    recorded_at: windowEnd,
    run_id: null,
    citations: [citation],
    report: {
      report: {
        window_start: "2026-01-01T00:00:00Z",
        window_end: windowEnd,
        route: "surface",
        prior_reflection_ids: [],
        findings: [
          { metric: "weight_kg", classification: z === null ? "INSUFFICIENT_DATA" : "WATCH", z, slope_per_week: null, rate_ratio: null, explanation: null, evidence: [citation] },
          { metric: "steps", classification: "NOISE", z: 0.1, slope_per_week: 0, rate_ratio: 1, explanation: null, evidence: [citation] },
        ],
      },
      episodic_count: 0,
    },
  };
}

describe("reflections", () => {
  it("groups findings in the weekly brief shape and builds a trend series", () => {
    const a = parseReflection(reflection("2026-01-08T00:00:00Z", 2.1));
    const b = parseReflection(reflection("2026-01-15T00:00:00Z", null));
    expect(a?.trending.map((f) => f.metric)).toEqual(["weight_kg"]);
    expect(a?.stable.map((f) => f.metric)).toEqual(["steps"]);
    expect(b?.insufficient.map((f) => f.metric)).toEqual(["weight_kg"]);
    const series = trendSeries([b!, a!]);
    expect([...series.metrics].sort()).toEqual(["steps", "weight_kg"]);
    expect(series.points.map((p) => p.weight_kg)).toEqual([2.1, null]);
  });

  it("ignores malformed payloads", () => {
    expect(parseReflection({ ...reflection("2026-01-08T00:00:00Z", 1), report: { nope: true } })).toBeNull();
  });
});

describe("readTurnDetail", () => {
  it("joins worker results to their plan steps", () => {
    const base: Omit<StoredEvent, "event_type" | "payload"> = {
      event_id: "01900000-0000-7000-8000-000000000001",
      seq: 1,
      timestamp: "2026-01-01T00:00:00Z",
      recorded_at: "2026-01-01T00:00:00Z",
      source_kind: "system",
      source_name: "planner",
      correlation_id: null,
      causation_id: null,
      citations: [],
      hash: "0".repeat(64),
      prev_hash: "0".repeat(64),
    };
    const detail = readTurnDetail([
      { ...base, event_type: "plan_created", payload: { plan: { plan_id: "p", rationale: "why", steps: [{ step_id: "s1", worker: "w", goal: "Synthetic goal", inputs: {} }] } } },
      {
        ...base,
        seq: 2,
        event_type: "worker_result_accepted",
        payload: {
          result: {
            worker: "w",
            step_id: "s1",
            attempt: 1,
            status: "ok",
            claims: [],
            tokens_used: 3,
            audit: { started_at: "2026-01-01T00:00:00Z", finished_at: "2026-01-01T00:00:01.5Z", tool_calls: [], llm_exchanges: [] },
          },
        },
      },
      { ...base, seq: 3, event_type: "run_completed", payload: { response_text: "Done [K871]" } },
    ]);
    expect(detail.workers.w?.step?.goal).toBe("Synthetic goal");
    expect(detail.workers.w?.durationMs).toBe(1500);
    expect(detail.responseText).toBe("Done [K871]");
  });
});
