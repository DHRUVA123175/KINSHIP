"use client";

/**
 * One specialist worker in a live turn: its task (the plan step it was given), each attempt's
 * timing and tool calls, its cited output, and any model exchanges. Live SSE data shows while the
 * worker runs; the audited result fills in the detail when the run segment ends.
 */
import { Bot, CheckCircle2, ChevronDown, CircleAlert, Clock, Loader2, Sparkles, Wrench } from "lucide-react";
import { useState } from "react";

import { CitationChip } from "@/components/CitationChip";
import { VerifierCard } from "@/components/VerifierCard";
import { WorkerOutputSummary } from "@/components/WorkerOutputSummary";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import type { WorkerLive } from "@/lib/store";
import type { WorkerDetail } from "@/lib/turn-audit";
import { cn, formatDuration, humanize, truncate } from "@/lib/utils";

const STATUS_TEXT: Record<string, string> = {
  ok: "Finished",
  insufficient_data: "Needs more information",
  partial: "Partly answered",
  failed: "Could not finish",
  escalate: "Raised for review",
};

function statusOf(live: WorkerLive): { running: boolean; status: string | null } {
  const last = live.attempts.at(-1);
  return { running: Boolean(last && last.endedAt === null), status: last?.status ?? null };
}

export function WorkerTraceCard({
  live,
  detail,
  subjectId,
  timeZone,
  now,
}: {
  live: WorkerLive;
  detail: WorkerDetail | undefined;
  subjectId: string;
  timeZone: string;
  now: number;
}) {
  const [showModel, setShowModel] = useState(false);
  const { running, status } = statusOf(live);
  const last = live.attempts.at(-1);
  const liveMs = last ? (last.endedAt ?? now) - last.startedAt : 0;
  const durationMs = detail?.durationMs || liveMs;
  const toolCalls = detail?.toolCalls.length
    ? detail.toolCalls.map((t) => ({ toolCallId: t.tool_call_id, tool: t.tool, status: t.status, durationMs: t.duration_ms }))
    : live.attempts.flatMap((attempt) => attempt.toolCalls);
  const ok = status === "ok";
  const headingId = `worker-${live.worker}`;

  return (
    <Card
      aria-labelledby={headingId}
      aria-busy={running}
      className={cn(
        "gap-4 border-l-4 transition-all duration-500",
        running ? "border-l-primary shadow-md motion-safe:animate-pulse-ring" : ok ? "border-l-success" : status ? "border-l-warning" : "border-l-border",
      )}
    >
      <CardHeader className="gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>
            <h3 id={headingId} className="flex items-center gap-2 text-base">
              <Bot className="size-4 text-primary" aria-hidden />
              {humanize(live.worker)}
            </h3>
          </CardTitle>
          <div className="flex items-center gap-2 text-sm">
            {running ? (
              <Badge variant="outline" className="gap-1 border-primary/40 text-primary">
                <Loader2 className="size-3 animate-spin" aria-hidden /> Working
              </Badge>
            ) : status ? (
              <Badge
                variant="outline"
                className={cn("gap-1", ok ? "border-success/40 bg-success/10 text-success" : "border-warning/50 bg-warning/10 text-warning")}
              >
                {ok ? <CheckCircle2 className="size-3" aria-hidden /> : <CircleAlert className="size-3" aria-hidden />}
                {STATUS_TEXT[status] ?? humanize(status)}
              </Badge>
            ) : null}
            <span className="flex items-center gap-1 font-mono text-xs text-muted-foreground tabular-nums">
              <Clock className="size-3" aria-hidden />
              {formatDuration(durationMs)}
            </span>
          </div>
        </div>
        {detail?.step ? (
          <p className="text-sm text-muted-foreground">
            <span className="font-medium text-foreground">Task: </span>
            {detail.step.goal}
          </p>
        ) : null}
      </CardHeader>

      <CardContent className="flex flex-col gap-4">
        <div>
          <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
            <Wrench className="size-3" aria-hidden /> Tool calls
          </h4>
          {toolCalls.length === 0 ? (
            <p className="text-sm text-muted-foreground">{running ? "Waiting for tools" : "No tools used"}</p>
          ) : (
            <ul className="flex flex-col gap-1.5">
              {toolCalls.map((call) => (
                <li key={call.toolCallId} className="flex flex-wrap items-center gap-2 text-sm motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-left-1">
                  <CitationChip
                    subjectId={subjectId}
                    citation={{ source: "tool_call", ref: call.toolCallId }}
                    label={call.tool}
                    timeZone={timeZone}
                  />
                  <span className={cn("text-xs", call.status === "ok" ? "text-success" : "text-warning")}>
                    {humanize(call.status)}
                  </span>
                  <span className="font-mono text-xs text-muted-foreground tabular-nums">{formatDuration(call.durationMs)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div>
          <h4 className="mb-2 text-xs font-semibold tracking-wide text-muted-foreground uppercase">Output</h4>
          {detail?.claims.length ? (
            <ul className="flex flex-col gap-2">
              {detail.claims.map((claim) => (
                <li key={claim.claim_id} className="rounded-md bg-muted/60 p-3 text-sm">
                  <p className="leading-relaxed">{claim.text}</p>
                  <div className="mt-2 flex flex-wrap items-center gap-1.5">
                    <Badge variant="secondary" className="text-xs">
                      {humanize(claim.kind)}
                    </Badge>
                    <span className="text-xs text-muted-foreground">confidence {Math.round(claim.confidence * 100)}%</span>
                    {claim.citations.map((citation, index) => (
                      <CitationChip key={`${citation.ref}-${index}`} subjectId={subjectId} citation={citation} timeZone={timeZone} />
                    ))}
                  </div>
                </li>
              ))}
            </ul>
          ) : last?.claimCount !== null && last?.claimCount !== undefined ? (
            <p className="text-sm text-muted-foreground">
              {last.claimCount} cited {last.claimCount === 1 ? "claim" : "claims"}
              {detail ? "" : ". Details load when the turn finishes."}
            </p>
          ) : (
            <p className="text-sm text-muted-foreground">{running ? "Working on it" : "No output"}</p>
          )}
        </div>

        <WorkerOutputSummary worker={live.worker} output={detail?.output ?? null} />

        <VerifierCard attempts={live.attempts} />

        {detail && detail.llmExchanges.length > 0 ? (
          <Collapsible open={showModel} onOpenChange={setShowModel}>
            <CollapsibleTrigger className="flex min-h-9 items-center gap-1 text-sm font-medium text-primary">
              <Sparkles className="size-3.5" aria-hidden />
              {detail.llmExchanges.length} model {detail.llmExchanges.length === 1 ? "call" : "calls"}
              <ChevronDown className={cn("size-3.5 transition-transform", showModel && "rotate-180")} aria-hidden />
            </CollapsibleTrigger>
            <CollapsibleContent className="mt-2 flex flex-col gap-2">
              {detail.llmExchanges.map((exchange, index) => (
                <div key={index} className="rounded-md border p-3 text-xs">
                  <p className="mb-1 font-medium">
                    {exchange.model} · {exchange.purpose} · {formatDuration(exchange.duration_ms)}
                  </p>
                  <p className="text-muted-foreground">Prompt (truncated)</p>
                  <pre className="mb-2 whitespace-pre-wrap break-words font-mono">{truncate(exchange.prompt, 600)}</pre>
                  <p className="text-muted-foreground">Response</p>
                  <pre className="whitespace-pre-wrap break-words font-mono">{truncate(exchange.response, 600)}</pre>
                </div>
              ))}
            </CollapsibleContent>
          </Collapsible>
        ) : null}
      </CardContent>
    </Card>
  );
}
