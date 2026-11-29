/**
 * Reading a turn's audit events (GET /v1/turns/{id}/audit) into the per-worker detail the live
 * viewer shows once a run segment ends: the plan step each worker was given (its input), the
 * accepted result (claims, output), measured timing, tool calls, and model exchanges (prompts
 * are already truncated by the backend).
 *
 * Schemas are lenient (`safeParse`) because payloads are written by several backend versions.
 */
import { z } from "zod";

import { citationSchema, jsonObjectSchema, type StoredEvent, type TurnAudit } from "@/lib/api";
import { citationCode } from "@/lib/citations";
import { emptyTurn, type TurnLive } from "@/lib/store";

const planSchema = z.object({
  plan: z.object({
    plan_id: z.string(),
    rationale: z.string().optional(),
    steps: z.array(
      z.object({
        step_id: z.string(),
        worker: z.string(),
        goal: z.string(),
        inputs: jsonObjectSchema.optional(),
        expected_output: z.string().nullish(),
      }),
    ),
  }),
});

const toolTraceSchema = z.object({
  tool_call_id: z.string(),
  tool: z.string(),
  status: z.string(),
  duration_ms: z.number(),
  error: z.string().nullish(),
});

const llmExchangeSchema = z.object({
  model: z.string(),
  purpose: z.string(),
  prompt: z.string(),
  response: z.string(),
  temperature: z.number().nullish(),
  prompt_tokens: z.number().nullish(),
  completion_tokens: z.number().nullish(),
  duration_ms: z.number(),
});

const claimSchema = z.object({
  claim_id: z.string(),
  kind: z.string(),
  text: z.string(),
  citations: z.array(citationSchema),
  confidence: z.number(),
});

const resultSchema = z.object({
  result: z.object({
    worker: z.string(),
    step_id: z.string(),
    attempt: z.number(),
    status: z.string(),
    claims: z.array(claimSchema).default([]),
    output: jsonObjectSchema.nullish(),
    tokens_used: z.number().default(0),
    audit: z.object({
      started_at: z.string(),
      finished_at: z.string(),
      tool_calls: z.array(toolTraceSchema).default([]),
      llm_exchanges: z.array(llmExchangeSchema).default([]),
    }),
  }),
});

export type PlanStepDetail = z.infer<typeof planSchema>["plan"]["steps"][number];
export type ClaimDetail = z.infer<typeof claimSchema>;
export type ToolTrace = z.infer<typeof toolTraceSchema>;
export type LlmExchange = z.infer<typeof llmExchangeSchema>;

export type WorkerDetail = {
  worker: string;
  stepId: string;
  attempt: number;
  status: string;
  claims: ClaimDetail[];
  output: Record<string, unknown> | null;
  tokensUsed: number;
  durationMs: number;
  toolCalls: ToolTrace[];
  llmExchanges: LlmExchange[];
  step: PlanStepDetail | null;
};

export type TurnDetail = {
  planRationale: string | null;
  steps: PlanStepDetail[];
  workers: Record<string, WorkerDetail>;
  responseText: string | null;
};

export function readTurnDetail(events: readonly StoredEvent[]): TurnDetail {
  const steps: PlanStepDetail[] = [];
  let planRationale: string | null = null;
  const workers: Record<string, WorkerDetail> = {};
  let responseText: string | null = null;
  for (const event of events) {
    if (event.event_type === "plan_created") {
      const parsed = planSchema.safeParse(event.payload);
      if (parsed.success) {
        steps.push(...parsed.data.plan.steps);
        planRationale = parsed.data.plan.rationale ?? null;
      }
    } else if (event.event_type === "worker_result_accepted") {
      const parsed = resultSchema.safeParse(event.payload);
      if (!parsed.success) continue;
      const result = parsed.data.result;
      workers[result.worker] = {
        worker: result.worker,
        stepId: result.step_id,
        attempt: result.attempt,
        status: result.status,
        claims: result.claims,
        output: result.output ?? null,
        tokensUsed: result.tokens_used,
        durationMs: Math.max(0, Date.parse(result.audit.finished_at) - Date.parse(result.audit.started_at)),
        toolCalls: result.audit.tool_calls,
        llmExchanges: result.audit.llm_exchanges,
        step: null,
      };
    } else if (event.event_type === "run_completed") {
      const text = event.payload.response_text;
      if (typeof text === "string") responseText = text;
    }
  }
  for (const detail of Object.values(workers)) {
    detail.step = steps.find((step) => step.step_id === detail.stepId) ?? null;
  }
  return { planRationale, steps, workers, responseText };
}

/**
 * A display state for a finished turn built from its audit, so the page server-renders the
 * result before the stream connects (and works after the live buffer has expired). The live
 * stream replaces it as soon as events arrive.
 *
 * Verification rows are inferred: the executor only accepts a worker result whose verifier
 * returned PASS, so every `worker_result_accepted` event implies a passing final attempt. The
 * verifier's name and earlier failed attempts are not in the audit, so they are not shown.
 */
export function seedTurnFromAudit(audit: TurnAudit): TurnLive | null {
  if (audit.turn.status !== "completed" && audit.turn.status !== "failed") return null;
  const detail = readTurnDetail(audit.events);
  const state = emptyTurn(audit.turn.turn_id);
  const at = Date.parse(audit.turn.updated_at);
  const run = audit.events.find((event) => event.event_type === "run_completed");
  const spans = run && Array.isArray(run.payload.audit_spans) ? run.payload.audit_spans : [];
  for (const span of spans) {
    if (span && typeof span === "object" && !Array.isArray(span) && typeof span.node === "string") {
      state.nodes[span.node] = at;
    }
  }
  const decisions = run && Array.isArray(run.payload.hitl_decisions) ? run.payload.hitl_decisions : [];
  for (const decision of decisions) {
    if (decision && typeof decision === "object" && !Array.isArray(decision)) {
      state.resolutions.push({
        decisionId: String(decision.request_id ?? ""),
        option: String(decision.option ?? ""),
        decidedBy: String(decision.decided_by ?? ""),
        at,
      });
    }
  }
  const seen = new Set<string>();
  for (const citation of run?.citations ?? []) {
    const key = `${citation.source}:${citation.ref}`;
    if (seen.has(key)) continue;
    seen.add(key);
    state.citations.push({
      code: citationCode(citation.ref),
      source: citation.source,
      ref: citation.ref,
      locator: citation.locator ?? null,
      quote: citation.quote ?? null,
    });
  }
  for (const worker of Object.values(detail.workers)) {
    state.workerOrder.push(worker.worker);
    state.workers[worker.worker] = {
      worker: worker.worker,
      firstSeenAt: at,
      attempts: [
        {
          attempt: worker.attempt,
          stepId: worker.stepId,
          startedAt: at - worker.durationMs,
          endedAt: at,
          status: worker.status,
          claimCount: worker.claims.length,
          toolCalls: worker.toolCalls.map((call) => ({
            toolCallId: call.tool_call_id,
            tool: call.tool,
            status: call.status,
            durationMs: call.duration_ms,
          })),
          verification: { verifier: "", verdict: "pass", defectCodes: [], at },
        },
      ],
    };
  }
  state.done = {
    status: audit.turn.status,
    response_text: detail.responseText ?? undefined,
    error: audit.turn.error_code ? { code: audit.turn.error_code, message: "The turn could not be completed." } : undefined,
    at,
  };
  return state;
}
