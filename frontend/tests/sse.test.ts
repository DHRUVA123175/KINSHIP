import { describe, expect, it } from "vitest";

import { connectTurnStream, createSseParser, parseTurnEvent, type SseMessage, type TurnEvent } from "@/lib/sse";

function collect(chunks: string[]): SseMessage[] {
  const out: SseMessage[] = [];
  const parser = createSseParser((m) => out.push(m));
  for (const chunk of chunks) parser.push(chunk);
  parser.end();
  return out;
}

describe("createSseParser", () => {
  it("parses messages split across arbitrary chunk boundaries and CRLF", () => {
    const wire = 'id: 1\r\nevent: audit\r\ndata: {"a":1}\r\n\r\n: ping\r\n\r\nid: 2\nevent: done\ndata: {"status":"completed"}\n\n';
    for (const size of [1, 2, 3, 7, wire.length]) {
      const chunks = wire.match(new RegExp(`[\\s\\S]{1,${size}}`, "g")) ?? [];
      const messages = collect(chunks);
      expect(messages.map((m) => [m.id, m.event, m.data])).toEqual([
        ["1", "audit", '{"a":1}'],
        ["2", "done", '{"status":"completed"}'],
      ]);
    }
  });

  it("joins multi-line data and ignores comments", () => {
    expect(collect(["data: a\ndata: b\n\n"])[0]?.data).toBe("a\nb");
    expect(collect([": keepalive\n\n"])).toEqual([]);
  });
});

describe("parseTurnEvent", () => {
  it("validates known events and drops unknown or malformed ones", () => {
    const ok = parseTurnEvent({ id: "5", event: "worker_start", data: '{"worker":"med_safety","step_id":"s1","attempt":1}', retry: null });
    expect(ok).toEqual({ id: 5, type: "worker_start", data: { worker: "med_safety", step_id: "s1", attempt: 1 } });
    expect(parseTurnEvent({ id: "6", event: "mystery", data: "{}", retry: null })).toBeNull();
    expect(parseTurnEvent({ id: "7", event: "worker_start", data: "{not json", retry: null })).toBeNull();
    expect(parseTurnEvent({ id: "8", event: "worker_start", data: '{"worker":1}', retry: null })).toBeNull();
  });

  it("keeps only well-formed citations in HITL evidence", () => {
    const event = parseTurnEvent({
      id: "9",
      event: "hitl_pause",
      data: JSON.stringify({
        decision_id: "d1",
        kind: "PlanApproval",
        request_id: "r:output",
        options: ["approve", "reject"],
        summary: "Synthetic draft",
        evidence: [
          { source: "event", ref: "01900000-0000-7000-8000-000000000001", retrieved_at: "2026-01-01T00:00:00Z" },
          { source: "nope" },
        ],
      }),
      retry: null,
    });
    expect(event?.type).toBe("hitl_pause");
    if (event?.type === "hitl_pause") expect(event.data.evidence).toHaveLength(1);
  });
});

function sseResponse(body: string, status = 200): Response {
  return new Response(body, { status, headers: { "content-type": status === 200 ? "text/event-stream" : "application/json" } });
}

describe("connectTurnStream", () => {
  it("reconnects with Last-Event-ID after an unexpected end and stops at done", async () => {
    const seen: (string | null)[] = [];
    const bodies = [
      'id: 1\nevent: audit\ndata: {"node":"planner","status":"ok","span_id":"p","finished_at":"x"}\n\n',
      'id: 2\nevent: done\ndata: {"status":"completed"}\n\n',
    ];
    const fetchImpl = (async (_url: string, init: RequestInit) => {
      seen.push(new Headers(init.headers).get("Last-Event-ID"));
      return sseResponse(bodies.shift() ?? "");
    }) as unknown as typeof fetch;
    const events: TurnEvent[] = [];
    let last = 0;
    const done = await connectTurnStream({
      turnId: "t1",
      signal: new AbortController().signal,
      lastEventId: () => last,
      onEvent: (event) => {
        events.push(event);
        last = event.id;
      },
      onState: () => undefined,
      fetchImpl,
      sleep: async () => undefined,
    });
    expect(done?.status).toBe("completed");
    expect(events.map((e) => e.type)).toEqual(["audit", "done"]);
    expect(seen).toEqual([null, "1"]);
  });

  it("gives up immediately on 404 with the backend error code", async () => {
    const states: string[] = [];
    let code = "";
    const fetchImpl = (async () =>
      sseResponse(JSON.stringify({ error: { code: "turn_not_found", message: "Turn not found.", request_id: "r" } }), 404)) as unknown as typeof fetch;
    const done = await connectTurnStream({
      turnId: "t1",
      signal: new AbortController().signal,
      lastEventId: () => 0,
      onEvent: () => undefined,
      onState: (state, error) => {
        states.push(state);
        if (error) code = error.code;
      },
      fetchImpl,
      sleep: async () => undefined,
    });
    expect(done).toBeNull();
    expect(states.at(-1)).toBe("error");
    expect(code).toBe("turn_not_found");
  });
});
