/**
 * Live turn state (Zustand), mutated only by SSE events through the pure `reduceTurn` reducer.
 *
 * The reducer is the single place that interprets the backend's event vocabulary, so the viewer
 * components stay presentational and the logic is unit-tested without a DOM. Events are applied
 * at most once: anything at or below `lastEventId` is ignored, except `done` and replayed events
 * (a replay after a server restart restarts numbering at 1).
 */
import { create } from "zustand";

import type { CitationSource, Citation } from "@/lib/api";
import type { ConnectionState, DoneData, TurnEvent } from "@/lib/sse";

// ---------------------------------------------------------------------------- pipeline
export type StageId =
  | "receive"
  | "load"
  | "classify"
  | "plan"
  | "work"
  | "aggregate"
  | "cite"
  | "review"
  | "deliver"
  | "record";

export const STAGES: readonly { id: StageId; label: string; description: string; nodes: readonly string[] }[] = [
  { id: "receive", label: "Receive", description: "Stores the message in the event log", nodes: ["inbound_event_router"] },
  { id: "load", label: "Recall", description: "Loads the care record and related memories", nodes: ["subject_loader"] },
  { id: "classify", label: "Triage", description: "Checks red flags and picks a route", nodes: ["intent_classifier"] },
  { id: "plan", label: "Plan", description: "Chooses which specialists to run", nodes: ["planner", "reflector", "escalation_handler"] },
  { id: "work", label: "Specialists", description: "Workers run and verifiers check them", nodes: ["executor"] },
  { id: "aggregate", label: "Combine", description: "Merges verified claims", nodes: ["aggregator"] },
  { id: "cite", label: "Cite", description: "Resolves every citation", nodes: ["citation_builder"] },
  { id: "review", label: "Review", description: "Waits for a person when approval is needed", nodes: ["hitl_gate"] },
  { id: "deliver", label: "Deliver", description: "Sends the cited answer on its channel", nodes: ["channel_adapter", "pause"] },
  { id: "record", label: "Record", description: "Writes the audited turn", nodes: ["audit_emitter", "memory_writer"] },
];

export type StageState = "pending" | "active" | "done" | "skipped" | "waiting" | "failed";

// ---------------------------------------------------------------------------- state shape
export type ToolCallLive = { toolCallId: string; tool: string; status: string; durationMs: number };

export type VerificationLive = { verifier: string; verdict: string; defectCodes: string[]; at: number };

export type AttemptLive = {
  attempt: number;
  stepId: string;
  startedAt: number;
  endedAt: number | null;
  status: string | null;
  claimCount: number | null;
  toolCalls: ToolCallLive[];
  verification: VerificationLive | null;
};

export type WorkerLive = { worker: string; firstSeenAt: number; attempts: AttemptLive[] };

export type CitationLive = {
  code: string;
  source: CitationSource;
  ref: string;
  locator: string | null;
  quote: string | null;
};

export type TokenLive =
  | { kind: "text"; text: string }
  | { kind: "citation"; code: string; ref: string; claimId: string | null };

export type HitlLive = {
  decisionId: string;
  kind: string;
  requestId: string;
  options: string[];
  summary: string;
  evidence: Citation[];
  pausedAt: number;
};

export type TimelineEntry = { id: number; type: TurnEvent["type"]; at: number; label: string };

export type TurnLive = {
  turnId: string;
  connection: ConnectionState | "idle";
  connectionError: { code: string; message: string } | null;
  lastEventId: number;
  startedAt: number | null;
  updatedAt: number | null;
  nodes: Record<string, number>;
  workers: Record<string, WorkerLive>;
  workerOrder: string[];
  citations: CitationLive[];
  tokens: TokenLive[];
  hitl: HitlLive | null;
  resolutions: { decisionId: string; option: string; decidedBy: string; at: number }[];
  done: (DoneData & { at: number }) | null;
  timeline: TimelineEntry[];
};

export const TIMELINE_LIMIT = 400;

export function emptyTurn(turnId: string): TurnLive {
  return {
    turnId,
    connection: "idle",
    connectionError: null,
    lastEventId: 0,
    startedAt: null,
    updatedAt: null,
    nodes: {},
    workers: {},
    workerOrder: [],
    citations: [],
    tokens: [],
    hitl: null,
    resolutions: [],
    done: null,
    timeline: [],
  };
}

// ---------------------------------------------------------------------------- reducer
function label(event: TurnEvent): string {
  switch (event.type) {
    case "token":
      return event.data.kind === "citation" ? `token citation ${event.data.text}` : "token";
    case "tool_call":
      return `${event.data.tool} ${event.data.status} in ${Math.round(event.data.duration_ms)} ms`;
    case "worker_start":
      return `${event.data.worker} started (attempt ${event.data.attempt})`;
    case "worker_end":
      return `${event.data.worker} finished: ${event.data.status}, ${event.data.claim_count} claims`;
    case "verification":
      return `${event.data.verifier}: ${event.data.verdict}`;
    case "citation":
      return `${event.data.code} ${event.data.source}`;
    case "hitl_pause":
      return `paused for ${event.data.kind}`;
    case "hitl_resume":
      return `resumed: ${event.data.option} by ${event.data.decided_by}`;
    case "audit":
      return "node" in event.data ? `${event.data.node} ${event.data.status}` : event.data.event_type;
    case "done":
      return `done: ${event.data.status}`;
  }
}

function updateAttempt(
  worker: WorkerLive,
  attempt: number,
  change: (current: AttemptLive) => AttemptLive,
): WorkerLive {
  return {
    ...worker,
    attempts: worker.attempts.map((item) => (item.attempt === attempt ? change(item) : item)),
  };
}

function ensureWorker(state: TurnLive, name: string, stepId: string, attempt: number, now: number): TurnLive {
  const existing = state.workers[name];
  if (existing?.attempts.some((item) => item.attempt === attempt)) return state;
  const fresh: AttemptLive = {
    attempt,
    stepId,
    startedAt: now,
    endedAt: null,
    status: null,
    claimCount: null,
    toolCalls: [],
    verification: null,
  };
  const worker: WorkerLive = existing
    ? { ...existing, attempts: [...existing.attempts, fresh].sort((a, b) => a.attempt - b.attempt) }
    : { worker: name, firstSeenAt: now, attempts: [fresh] };
  return {
    ...state,
    workers: { ...state.workers, [name]: worker },
    workerOrder: existing ? state.workerOrder : [...state.workerOrder, name],
  };
}

function apply(state: TurnLive, event: TurnEvent, now: number): TurnLive {
  switch (event.type) {
    case "audit": {
      if (!("node" in event.data)) return state;
      return { ...state, nodes: { ...state.nodes, [event.data.node]: now } };
    }
    case "worker_start":
      return ensureWorker(state, event.data.worker, event.data.step_id, event.data.attempt, now);
    case "tool_call": {
      const name = event.data.worker;
      if (!name || !state.workers[name]) return state;
      const worker = state.workers[name];
      const last = worker.attempts.at(-1);
      if (!last) return state;
      const call: ToolCallLive = {
        toolCallId: event.data.tool_call_id,
        tool: event.data.tool,
        status: event.data.status,
        durationMs: event.data.duration_ms,
      };
      if (last.toolCalls.some((item) => item.toolCallId === call.toolCallId)) return state;
      return {
        ...state,
        workers: {
          ...state.workers,
          [name]: updateAttempt(worker, last.attempt, (a) => ({ ...a, toolCalls: [...a.toolCalls, call] })),
        },
      };
    }
    case "worker_end": {
      const seeded = ensureWorker(state, event.data.worker, event.data.step_id, event.data.attempt, now);
      const worker = seeded.workers[event.data.worker];
      if (!worker) return seeded;
      return {
        ...seeded,
        workers: {
          ...seeded.workers,
          [event.data.worker]: updateAttempt(worker, event.data.attempt, (a) => ({
            ...a,
            endedAt: now,
            status: event.data.status,
            claimCount: event.data.claim_count,
          })),
        },
      };
    }
    case "verification": {
      const seeded = ensureWorker(state, event.data.worker, event.data.step_id, event.data.attempt, now);
      const worker = seeded.workers[event.data.worker];
      if (!worker) return seeded;
      return {
        ...seeded,
        workers: {
          ...seeded.workers,
          [event.data.worker]: updateAttempt(worker, event.data.attempt, (a) => ({
            ...a,
            endedAt: a.endedAt ?? now,
            verification: {
              verifier: event.data.verifier,
              verdict: event.data.verdict,
              defectCodes: event.data.defect_codes,
              at: now,
            },
          })),
        },
      };
    }
    case "citation": {
      const exists = state.citations.some((c) => c.code === event.data.code && c.ref === event.data.ref);
      if (exists) return state;
      const citation: CitationLive = {
        code: event.data.code,
        source: event.data.source,
        ref: event.data.ref,
        locator: event.data.locator ?? null,
        quote: event.data.quote ?? null,
      };
      return { ...state, citations: [...state.citations, citation] };
    }
    case "token": {
      if (event.data.kind === "text") {
        if (!event.data.text) return state;
        return { ...state, tokens: [...state.tokens, { kind: "text", text: event.data.text }] };
      }
      if (event.data.kind === "citation" && event.data.citation_ref) {
        return {
          ...state,
          tokens: [
            ...state.tokens,
            {
              kind: "citation",
              code: event.data.text,
              ref: event.data.citation_ref,
              claimId: event.data.claim_id ?? null,
            },
          ],
        };
      }
      return state;
    }
    case "hitl_pause":
      return {
        ...state,
        hitl: {
          decisionId: event.data.decision_id,
          kind: event.data.kind,
          requestId: event.data.request_id,
          options: event.data.options,
          summary: event.data.summary,
          // The gate's evidence can repeat a citation once per graph stage that collected it.
          evidence: event.data.evidence.filter(
            (citation, index, all) =>
              all.findIndex((other) => other.source === citation.source && other.ref === citation.ref) === index,
          ),
          pausedAt: now,
        },
      };
    case "hitl_resume":
      return {
        ...state,
        hitl: state.hitl?.decisionId === event.data.decision_id ? null : state.hitl,
        done: null,
        resolutions: [
          ...state.resolutions,
          { decisionId: event.data.decision_id, option: event.data.option, decidedBy: event.data.decided_by, at: now },
        ],
      };
    case "done":
      return { ...state, done: { ...event.data, at: now } };
  }
}

export function reduceTurn(state: TurnLive, event: TurnEvent, now: number): TurnLive {
  const replayed = event.type === "done" ? event.data.replayed === true : false;
  if (event.id > 0 && event.id <= state.lastEventId && event.type !== "done" && !replayed) return state;
  const next = apply(state, event, now);
  const timeline = [...next.timeline, { id: event.id, type: event.type, at: now, label: label(event) }];
  return {
    ...next,
    lastEventId: Math.max(state.lastEventId, event.id),
    startedAt: state.startedAt ?? now,
    updatedAt: now,
    timeline: timeline.length > TIMELINE_LIMIT ? timeline.slice(-TIMELINE_LIMIT) : timeline,
  };
}

// ---------------------------------------------------------------------------- derived views
export type TurnPhase = "connecting" | "running" | "paused" | "completed" | "failed";

export function turnPhase(state: TurnLive): TurnPhase {
  if (state.done?.status === "completed") return "completed";
  if (state.done?.status === "failed") return "failed";
  if (state.done?.status === "paused" || state.hitl) return "paused";
  if (state.startedAt === null) return "connecting";
  return "running";
}

/** Each pipeline stage's state, inferred from which graph nodes have reported audit spans. */
export function stageStates(state: TurnLive): Record<StageId, StageState> {
  const phase = turnPhase(state);
  const reached = STAGES.map((stage) => stage.nodes.some((node) => node in state.nodes));
  const lastReached = reached.lastIndexOf(true);
  const result = {} as Record<StageId, StageState>;
  STAGES.forEach((stage, index) => {
    let value: StageState;
    if (reached[index]) value = "done";
    else if (stage.id === "review" && phase === "paused") value = "waiting";
    // The review gate reports no audit span; once a later stage ran it either approved
    // (a resolution exists) or was not needed.
    else if (stage.id === "review" && index < lastReached) value = state.resolutions.length > 0 ? "done" : "skipped";
    else if (index < lastReached) value = "skipped";
    else if (index === lastReached + 1 && phase === "running") value = "active";
    else if (index === lastReached + 1 && phase === "failed") value = "failed";
    else if (phase === "completed") value = "skipped";
    else value = "pending";
    result[stage.id] = value;
  });
  return result;
}

// ---------------------------------------------------------------------------- store
type TurnStore = {
  turns: Record<string, TurnLive>;
  apply: (turnId: string, event: TurnEvent) => void;
  setConnection: (turnId: string, connection: ConnectionState, error?: { code: string; message: string }) => void;
  reset: (turnId: string) => void;
};

export const useTurnStore = create<TurnStore>()((set) => ({
  turns: {},
  apply: (turnId, event) =>
    set((store) => ({
      turns: { ...store.turns, [turnId]: reduceTurn(store.turns[turnId] ?? emptyTurn(turnId), event, Date.now()) },
    })),
  setConnection: (turnId, connection, error) =>
    set((store) => {
      const current = store.turns[turnId] ?? emptyTurn(turnId);
      return {
        turns: {
          ...store.turns,
          [turnId]: { ...current, connection, connectionError: error ?? (connection === "error" ? current.connectionError : null) },
        },
      };
    }),
  reset: (turnId) => set((store) => ({ turns: { ...store.turns, [turnId]: emptyTurn(turnId) } })),
}));

export function useTurn(turnId: string): TurnLive {
  return useTurnStore((store) => store.turns[turnId]) ?? emptyTurnFor(turnId);
}

const EMPTY_CACHE = new Map<string, TurnLive>();
function emptyTurnFor(turnId: string): TurnLive {
  let value = EMPTY_CACHE.get(turnId);
  if (!value) {
    value = emptyTurn(turnId);
    EMPTY_CACHE.set(turnId, value);
  }
  return value;
}
