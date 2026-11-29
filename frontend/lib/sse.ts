/**
 * SSE client for `GET /v1/turns/{turn_id}/stream` (through the same-origin proxy).
 *
 * `fetch` with a streaming body is used instead of `EventSource` for control the native API does
 * not give: sending `Last-Event-ID` on our own reconnects, reading the error envelope on 401/404,
 * stopping cleanly when the server ends a run segment with `done`, and bounded backoff.
 *
 * Layers, each testable on its own:
 * - `createSseParser`: bytes-agnostic line parser per the WHATWG event-stream format.
 * - `parseTurnEvent`: validates one message against the backend's event vocabulary.
 * - `readTurnStream`: one HTTP connection.
 * - `connectTurnStream`: the reconnecting session used by the live turn viewer.
 */
import { z } from "zod";

import { citationSchema, CITATION_SOURCES, toApiError, type ApiRequestError } from "@/lib/api";

// ---------------------------------------------------------------------------- wire format
export type SseMessage = { id: string | null; event: string; data: string; retry: number | null };

/** Incremental parser. Feed text chunks in any split; complete messages are emitted in order. */
export function createSseParser(onMessage: (message: SseMessage) => void) {
  let buffer = "";
  let data: string[] = [];
  let event = "";
  let id: string | null = null;
  let retry: number | null = null;

  const dispatch = () => {
    if (data.length > 0) onMessage({ id, event: event || "message", data: data.join("\n"), retry });
    data = [];
    event = "";
    retry = null;
  };

  const line = (raw: string) => {
    if (raw === "") return dispatch();
    if (raw.startsWith(":")) return;
    const colon = raw.indexOf(":");
    const field = colon === -1 ? raw : raw.slice(0, colon);
    let value = colon === -1 ? "" : raw.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "data") data.push(value);
    else if (field === "event") event = value;
    else if (field === "id" && !value.includes("\0")) id = value;
    else if (field === "retry" && /^\d+$/.test(value)) retry = Number(value);
  };

  return {
    push(chunk: string) {
      buffer += chunk;
      for (;;) {
        const match = /\r\n|\r|\n/.exec(buffer);
        if (!match) break;
        // A lone trailing CR may be the first half of CRLF; wait for the next chunk.
        if (match[0] === "\r" && match.index === buffer.length - 1) break;
        line(buffer.slice(0, match.index));
        buffer = buffer.slice(match.index + match[0].length);
      }
    },
    end() {
      if (buffer) line(buffer);
      buffer = "";
      dispatch();
    },
  };
}

// ---------------------------------------------------------------------------- event vocabulary
const auditLive = z.object({
  node: z.string(),
  status: z.string(),
  span_id: z.string(),
  finished_at: z.string(),
});
const auditReplay = z.object({ event_id: z.string(), event_type: z.string() });

const doneSchema = z.object({
  status: z.enum(["paused", "completed", "failed", "queued", "running"]),
  response_text: z.string().optional(),
  decision_id: z.string().optional(),
  error: z.object({ code: z.string(), message: z.string() }).optional(),
  replayed: z.boolean().optional(),
});

export const turnEventSchemas = {
  token: z.object({
    kind: z.enum(["text", "citation", "status", "end"]),
    text: z.string(),
    claim_id: z.string().optional(),
    citation_ref: z.string().optional(),
  }),
  tool_call: z.object({
    tool_call_id: z.string(),
    tool: z.string(),
    status: z.string(),
    duration_ms: z.number(),
    worker: z.string().nullish(),
  }),
  worker_start: z.object({ worker: z.string(), step_id: z.string(), attempt: z.number().int() }),
  worker_end: z.object({
    worker: z.string(),
    step_id: z.string(),
    attempt: z.number().int(),
    status: z.string(),
    claim_count: z.number().int(),
  }),
  verification: z.object({
    worker: z.string(),
    step_id: z.string(),
    attempt: z.number().int(),
    verifier: z.string(),
    verdict: z.string(),
    defect_codes: z.array(z.string()),
  }),
  citation: z.object({
    code: z.string(),
    source: z.enum(CITATION_SOURCES),
    ref: z.string(),
    locator: z.string().nullish(),
    quote: z.string().nullish(),
  }),
  hitl_pause: z.object({
    decision_id: z.string(),
    kind: z.string(),
    request_id: z.string(),
    options: z.array(z.string()),
    summary: z.string(),
    evidence: z.array(z.unknown()).transform((items) =>
      items.flatMap((item) => {
        const parsed = citationSchema.safeParse(item);
        return parsed.success ? [parsed.data] : [];
      }),
    ),
  }),
  hitl_resume: z.object({ decision_id: z.string(), option: z.string(), decided_by: z.string() }),
  audit: z.union([auditLive, auditReplay]),
  done: doneSchema,
} as const;

export type TurnEventType = keyof typeof turnEventSchemas;
export type TurnEvent = {
  [K in TurnEventType]: { id: number; type: K; data: z.infer<(typeof turnEventSchemas)[K]> };
}[TurnEventType];
export type DoneData = z.infer<typeof doneSchema>;

/** Validate one SSE message. Unknown or malformed events return null and are skipped. */
export function parseTurnEvent(message: SseMessage): TurnEvent | null {
  if (!(message.event in turnEventSchemas)) return null;
  const type = message.event as TurnEventType;
  const id = message.id !== null && /^\d+$/.test(message.id) ? Number(message.id) : 0;
  let json: unknown;
  try {
    json = JSON.parse(message.data);
  } catch {
    return null;
  }
  const parsed = turnEventSchemas[type].safeParse(json);
  if (!parsed.success) return null;
  return { id, type, data: parsed.data } as TurnEvent;
}

// ---------------------------------------------------------------------------- one connection
export type StreamEnd = { reason: "done"; done: DoneData } | { reason: "eof" };

export class StreamHttpError extends Error {
  override name = "StreamHttpError";
  constructor(readonly apiError: ApiRequestError) {
    super(apiError.message);
  }
}

export function streamUrl(turnId: string): string {
  return `/api/proxy/v1/turns/${encodeURIComponent(turnId)}/stream`;
}

export async function readTurnStream(options: {
  turnId: string;
  lastEventId: number;
  signal: AbortSignal;
  onOpen?: () => void;
  onEvent: (event: TurnEvent) => void;
  fetchImpl?: typeof fetch;
}): Promise<StreamEnd> {
  const fetcher = options.fetchImpl ?? fetch;
  const headers: Record<string, string> = { Accept: "text/event-stream" };
  if (options.lastEventId > 0) headers["Last-Event-ID"] = String(options.lastEventId);
  const response = await fetcher(streamUrl(options.turnId), {
    headers,
    signal: options.signal,
    cache: "no-store",
    credentials: "same-origin",
  });
  if (!response.ok || !response.body) {
    let body: unknown = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    throw new StreamHttpError(toApiError(response.status, body, response.headers.get("retry-after")));
  }
  options.onOpen?.();
  let done: DoneData | null = null;
  const parser = createSseParser((message) => {
    const event = parseTurnEvent(message);
    if (!event) return;
    options.onEvent(event);
    if (event.type === "done") done = event.data;
  });
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  try {
    for (;;) {
      const { value, done: finished } = await reader.read();
      if (finished) break;
      parser.push(value);
      if (done) break;
    }
    parser.end();
  } finally {
    reader.releaseLock();
  }
  const final: DoneData | null = done;
  return final ? { reason: "done", done: final } : { reason: "eof" };
}

// ---------------------------------------------------------------------------- session
export type ConnectionState = "connecting" | "open" | "reconnecting" | "closed" | "error";

export const RECONNECT_DELAYS_MS = [500, 1000, 2000, 4000, 8000, 15000] as const;
const MAX_RECONNECTS = 8;

/**
 * Keep a turn stream connected until the server ends a run segment (`done`), the caller aborts,
 * or a non-retryable HTTP error occurs (401, 403, 404). `lastEventId` is read on every attempt so
 * reconnects resume after the last applied event.
 */
export async function connectTurnStream(options: {
  turnId: string;
  signal: AbortSignal;
  lastEventId: () => number;
  onEvent: (event: TurnEvent) => void;
  onState: (state: ConnectionState, error?: ApiRequestError) => void;
  fetchImpl?: typeof fetch;
  sleep?: (ms: number, signal: AbortSignal) => Promise<void>;
}): Promise<DoneData | null> {
  const sleep = options.sleep ?? abortableSleep;
  let failures = 0;
  options.onState("connecting");
  while (!options.signal.aborted) {
    try {
      const end = await readTurnStream({
        turnId: options.turnId,
        lastEventId: options.lastEventId(),
        signal: options.signal,
        onOpen: () => {
          failures = 0;
          options.onState("open");
        },
        onEvent: options.onEvent,
        fetchImpl: options.fetchImpl,
      });
      if (end.reason === "done") {
        options.onState("closed");
        return end.done;
      }
    } catch (error) {
      if (options.signal.aborted) break;
      if (error instanceof StreamHttpError && [401, 403, 404].includes(error.apiError.status)) {
        options.onState("error", error.apiError);
        return null;
      }
    }
    failures += 1;
    if (failures > MAX_RECONNECTS) {
      options.onState("error");
      return null;
    }
    options.onState("reconnecting");
    const delay = RECONNECT_DELAYS_MS[Math.min(failures - 1, RECONNECT_DELAYS_MS.length - 1)] ?? 15000;
    await sleep(delay, options.signal);
  }
  options.onState("closed");
  return null;
}

function abortableSleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        resolve();
      },
      { once: true },
    );
  });
}
