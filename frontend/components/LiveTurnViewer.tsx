"use client";

/**
 * Live turn viewer: watch one KINSHIP turn think.
 *
 * - A pipeline tracker lights each graph stage as its audit span arrives.
 * - Worker cards appear when a specialist starts, show tool calls as they happen, and settle into
 *   their verified result. Verifier rows show each attempt's verdict and retries.
 * - The answer streams token by token with citation chips inline; every source is listed and opens
 *   its record.
 * - A human review pause opens the HITL dialog; resolving it resumes the same stream.
 * - A raw event log shows the exact SSE sequence for anyone who wants to see the machinery.
 *
 * Data flow: lib/sse.ts (fetch stream, reconnect with Last-Event-ID) -> lib/store.ts reducer
 * (Zustand). When a run segment ends, the turn's audit (TanStack Query) fills in task, output,
 * timing, and model calls per worker.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  Circle,
  ListTree,
  Loader2,
  Minus,
  PauseCircle,
  Radio,
  RefreshCw,
  ShieldQuestion,
  WifiOff,
  X,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { CitationChip } from "@/components/CitationChip";
import { HITLDialog } from "@/components/HITLDialog";
import { WorkerTraceCard } from "@/components/WorkerTraceCard";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Skeleton } from "@/components/ui/skeleton";
import { browserApi, type CitationSource } from "@/lib/api";
import { SOURCE_LABELS, splitReferenceCodes } from "@/lib/citations";
import { connectTurnStream } from "@/lib/sse";
import {
  STAGES,
  stageStates,
  turnPhase,
  useTurn,
  useTurnStore,
  type CitationLive,
  type StageState,
  type TurnLive,
  type TurnPhase,
} from "@/lib/store";
import { queryKeys, turnAuditQuery } from "@/lib/queries";
import { readTurnDetail, seedTurnFromAudit } from "@/lib/turn-audit";
import { cn, formatDuration, humanize } from "@/lib/utils";

// ---------------------------------------------------------------------------- hooks
function useNow(active: boolean, intervalMs = 250): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(timer);
  }, [active, intervalMs]);
  return now;
}

/** Owns the SSE connection. `segment` increments to reconnect after a HITL resolution. */
function useTurnStream(turnId: string, segment: number, skip: boolean) {
  useEffect(() => {
    if (skip) return;
    const controller = new AbortController();
    const { apply, setConnection } = useTurnStore.getState();
    void connectTurnStream({
      turnId,
      signal: controller.signal,
      lastEventId: () => useTurnStore.getState().turns[turnId]?.lastEventId ?? 0,
      onEvent: (event) => apply(turnId, event),
      onState: (state, error) =>
        setConnection(turnId, state, error ? { code: error.code, message: error.message } : undefined),
    });
    return () => controller.abort();
    // `skip` is evaluated when a segment starts; flipping it mid-segment must not reconnect.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [turnId, segment]);
}

// ---------------------------------------------------------------------------- pipeline
const STAGE_ICON: Record<StageState, typeof Check> = {
  done: Check,
  active: Loader2,
  waiting: PauseCircle,
  skipped: Minus,
  failed: X,
  pending: Circle,
};

const STAGE_STYLE: Record<StageState, string> = {
  done: "border-primary bg-primary text-primary-foreground",
  active: "border-primary bg-background text-primary motion-safe:animate-pulse-ring",
  waiting: "border-warning bg-warning/15 text-warning motion-safe:animate-pulse",
  skipped: "border-dashed border-muted-foreground/40 bg-muted text-muted-foreground",
  failed: "border-destructive bg-destructive/10 text-destructive",
  pending: "border-border bg-background text-muted-foreground/50",
};

const STAGE_STATE_TEXT: Record<StageState, string> = {
  done: "done",
  active: "in progress",
  waiting: "waiting for you",
  skipped: "not needed",
  failed: "stopped here",
  pending: "not started",
};

function PipelineTracker({ live }: { live: TurnLive }) {
  const states = stageStates(live);
  const scroller = useRef<HTMLElement>(null);
  const current = STAGES.find((stage) => states[stage.id] === "active" || states[stage.id] === "waiting")?.id ?? null;
  // On narrow screens the tracker scrolls sideways; keep the current stage in view.
  useEffect(() => {
    const container = scroller.current;
    const target = current ? container?.querySelector<HTMLElement>(`[data-stage="${current}"]`) : null;
    if (!container || !target) return;
    container.scrollTo({ left: target.offsetLeft - container.clientWidth / 2 + target.clientWidth / 2, behavior: "smooth" });
  }, [current]);
  return (
    <nav ref={scroller} aria-label="Turn progress" className="relative -mx-1 overflow-x-auto pb-1">
      <ol className="flex min-w-max items-start px-1">
        {STAGES.map((stage, index) => {
          const state = states[stage.id];
          const Icon = STAGE_ICON[state];
          return (
            <li key={stage.id} data-stage={stage.id} className="flex items-start" aria-current={state === "active" || state === "waiting" ? "step" : undefined}>
              <div className="flex w-[4.75rem] flex-col items-center gap-1.5 text-center" title={stage.description}>
                <span
                  className={cn(
                    "flex size-8 items-center justify-center rounded-full border-2 transition-all duration-500",
                    STAGE_STYLE[state],
                  )}
                >
                  <Icon className={cn("size-4", state === "active" && "animate-spin")} aria-hidden />
                </span>
                <span className={cn("text-xs font-medium", state === "pending" || state === "skipped" ? "text-muted-foreground" : "text-foreground")}>
                  {stage.label}
                </span>
                <span className="sr-only">
                  {stage.description}: {STAGE_STATE_TEXT[state]}
                </span>
              </div>
              {index < STAGES.length - 1 ? (
                <span
                  aria-hidden
                  className={cn(
                    "mt-4 h-0.5 w-4 shrink-0 rounded-full transition-colors duration-500",
                    state === "done" ? "bg-primary" : "bg-border",
                  )}
                />
              ) : null}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

// ---------------------------------------------------------------------------- header
const PHASE_META: Record<TurnPhase, { label: string; icon: typeof Loader2; style: string; spin?: boolean }> = {
  connecting: { label: "Connecting", icon: Loader2, style: "text-muted-foreground", spin: true },
  running: { label: "Working", icon: Loader2, style: "border-primary/40 text-primary", spin: true },
  paused: { label: "Waiting for your review", icon: ShieldQuestion, style: "border-warning/50 bg-warning/10 text-warning" },
  completed: { label: "Done", icon: CheckCircle2, style: "border-success/40 bg-success/10 text-success" },
  failed: { label: "Did not finish", icon: AlertTriangle, style: "border-destructive/40 bg-destructive/10 text-destructive" },
};

function ConnectionPill({ live }: { live: TurnLive }) {
  if (live.connection === "open") {
    return (
      <span className="flex items-center gap-1.5 text-xs text-success">
        <Radio className="size-3.5 motion-safe:animate-pulse" aria-hidden /> Live
      </span>
    );
  }
  if (live.connection === "reconnecting") {
    return (
      <span className="flex items-center gap-1.5 text-xs text-warning">
        <RefreshCw className="size-3.5 animate-spin" aria-hidden /> Reconnecting
      </span>
    );
  }
  if (live.connection === "error") {
    return (
      <span className="flex items-center gap-1.5 text-xs text-destructive">
        <WifiOff className="size-3.5" aria-hidden /> Disconnected
      </span>
    );
  }
  return null;
}

// ---------------------------------------------------------------------------- answer
type AnswerPart = { kind: "text"; text: string } | { kind: "cite"; citation: CitationLive | null; code: string };

function answerParts(live: TurnLive, fallbackText: string | null): AnswerPart[] {
  const byRef = new Map(live.citations.map((c) => [c.ref, c]));
  const byCode = new Map(live.citations.map((c) => [c.code, c]));
  if (live.tokens.length > 0) {
    return live.tokens.map((token) =>
      token.kind === "text"
        ? { kind: "text", text: token.text }
        : { kind: "cite", code: token.code, citation: byRef.get(token.ref) ?? { code: token.code, ref: token.ref, source: "event", locator: null, quote: null } },
    );
  }
  const text = live.done?.response_text || fallbackText;
  if (!text) return [];
  return splitReferenceCodes(text).map((part) =>
    part.kind === "text" ? part : { kind: "cite", code: part.code, citation: byCode.get(part.code) ?? null },
  );
}

function Answer({ parts, subjectId, timeZone, streaming }: { parts: AnswerPart[]; subjectId: string; timeZone: string; streaming: boolean }) {
  // Paragraphs split on newlines inside text parts.
  const paragraphs: AnswerPart[][] = [[]];
  for (const part of parts) {
    if (part.kind === "text" && part.text.includes("\n")) {
      const pieces = part.text.split("\n");
      pieces.forEach((piece, index) => {
        if (piece) paragraphs.at(-1)?.push({ kind: "text", text: piece });
        if (index < pieces.length - 1) paragraphs.push([]);
      });
    } else {
      paragraphs.at(-1)?.push(part);
    }
  }
  const visible = paragraphs.filter((paragraph) => paragraph.length > 0);
  return (
    <div className="flex flex-col gap-3 text-[0.95rem] leading-relaxed">
      {visible.map((paragraph, pIndex) => (
        <p key={pIndex}>
          {paragraph.map((part, index) =>
            part.kind === "text" ? (
              <span key={index}>{part.text}</span>
            ) : part.citation ? (
              <CitationChip key={index} subjectId={subjectId} citation={part.citation} timeZone={timeZone} className="mx-0.5" />
            ) : (
              <span key={index} className="mx-0.5 font-mono text-xs text-muted-foreground">
                [{part.code}]
              </span>
            ),
          )}
          {streaming && pIndex === visible.length - 1 ? (
            <span aria-hidden className="ml-0.5 inline-block h-4 w-1.5 translate-y-0.5 animate-pulse rounded-sm bg-primary" />
          ) : null}
        </p>
      ))}
    </div>
  );
}

function SourceList({ citations, subjectId, timeZone }: { citations: CitationLive[]; subjectId: string; timeZone: string }) {
  const counts = citations.reduce<Record<CitationSource, number>>(
    (acc, c) => ({ ...acc, [c.source]: acc[c.source] + 1 }),
    { event: 0, tool_call: 0, document: 0 },
  );
  return (
    <div>
      <p className="mb-2 text-xs text-muted-foreground">
        {(Object.keys(counts) as CitationSource[])
          .filter((source) => counts[source] > 0)
          .map((source) => `${counts[source]} ${SOURCE_LABELS[source].toLowerCase()}${counts[source] === 1 ? "" : "s"}`)
          .join(" · ")}
      </p>
      <ol className="flex flex-col gap-2">
        {citations.map((citation, index) => (
          <li key={`${citation.code}-${citation.ref}`} className="flex items-start gap-2 text-sm motion-safe:animate-in motion-safe:fade-in">
            <span className="w-5 shrink-0 pt-0.5 text-right font-mono text-xs text-muted-foreground">{index + 1}</span>
            <CitationChip subjectId={subjectId} citation={citation} timeZone={timeZone} />
            <span className="min-w-0 pt-0.5 text-muted-foreground">
              {SOURCE_LABELS[citation.source]}
              {citation.source === "document" ? (
                <span className="block truncate font-mono text-xs">{citation.ref.replace(/^kb:\/\/[^/]+\//, "")}</span>
              ) : null}
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}

// ---------------------------------------------------------------------------- event log
function EventLog({ live }: { live: TurnLive }) {
  const [open, setOpen] = useState(false);
  const start = live.startedAt ?? 0;
  return (
    <Collapsible open={open} onOpenChange={setOpen}>
      <Card>
        <CardHeader>
          <CollapsibleTrigger className="flex min-h-11 w-full items-center justify-between gap-2 text-left">
            <span className="flex items-center gap-2 font-semibold">
              <ListTree className="size-4 text-primary" aria-hidden />
              Event stream
              <Badge variant="secondary" className="font-mono">
                {live.timeline.length}
              </Badge>
            </span>
            <ChevronDown className={cn("size-4 transition-transform", open && "rotate-180")} aria-hidden />
          </CollapsibleTrigger>
        </CardHeader>
        <CollapsibleContent>
          <CardContent>
            <ol className="max-h-96 overflow-y-auto rounded-md bg-muted/50 p-3 font-mono text-xs" aria-label="Raw server-sent events">
              {live.timeline.map((entry, index) => (
                <li key={`${entry.id}-${index}`} className="grid grid-cols-[3rem_5.5rem_7rem_1fr] gap-2 py-0.5">
                  <span className="text-muted-foreground">#{entry.id}</span>
                  <span className="text-muted-foreground tabular-nums">+{formatDuration(entry.at - start)}</span>
                  <span className="text-primary">{entry.type}</span>
                  <span className="break-words">{entry.label}</span>
                </li>
              ))}
            </ol>
          </CardContent>
        </CollapsibleContent>
      </Card>
    </Collapsible>
  );
}

// ---------------------------------------------------------------------------- viewer
export function LiveTurnViewer({
  turnId,
  subjectId,
  subjectName,
  timeZone,
  channel,
  createdAt,
}: {
  turnId: string;
  subjectId: string;
  subjectName: string;
  timeZone: string;
  channel: string;
  createdAt: string;
}) {
  const queryClient = useQueryClient();
  const streamed = useTurn(turnId);
  const [segment, setSegment] = useState(0);
  const [dialogOpen, setDialogOpen] = useState(false);
  const skipConnect = streamed.done !== null && segment === 0;
  useTurnStream(turnId, segment, skipConnect);

  // The audit is prefetched on the server; for a finished turn it seeds the whole view so the
  // result renders before (or without) the live stream.
  const audit = useQuery(turnAuditQuery(browserApi, turnId));
  const seed = useMemo(() => (audit.data ? seedTurnFromAudit(audit.data) : null), [audit.data]);
  // Keep showing the seeded result while the stream replays, then switch to the streamed state
  // once it is complete, so a finished turn never flashes back through partial states.
  const live =
    seed && streamed.done === null
      ? { ...seed, connection: streamed.connection, connectionError: streamed.connectionError, timeline: streamed.timeline }
      : streamed;
  const phase = turnPhase(live);
  const settled = phase === "completed" || phase === "failed" || phase === "paused";
  const now = useNow(!settled);
  const detail = useMemo(() => (audit.data ? readTurnDetail(audit.data.events) : null), [audit.data]);

  // Refresh turn-derived data when a segment settles.
  const settledAt = live.done?.at ?? null;
  useEffect(() => {
    if (settledAt === null) return;
    void queryClient.invalidateQueries({ queryKey: queryKeys.turnAudit(turnId) });
    void queryClient.invalidateQueries({ queryKey: queryKeys.turns(subjectId) });
    void queryClient.invalidateQueries({ queryKey: queryKeys.subject(subjectId) });
  }, [settledAt, queryClient, turnId, subjectId]);

  // Open the review dialog when a pause arrives.
  const pausedDecision = live.hitl?.decisionId ?? null;
  const lastOpened = useRef<string | null>(null);
  useEffect(() => {
    if (pausedDecision && lastOpened.current !== pausedDecision) {
      lastOpened.current = pausedDecision;
      setDialogOpen(true);
    }
  }, [pausedDecision]);

  const onResolved = useCallback(() => {
    setDialogOpen(false);
    setSegment((value) => value + 1);
  }, []);

  // Elapsed time uses server timestamps (turn created and last updated), so a turn that finished
  // before the page connected still shows its real duration.
  const started = Date.parse(createdAt);
  const finished = audit.data ? Date.parse(audit.data.turn.updated_at) : null;
  const runningElapsed = Math.max(0, settled ? (finished ?? started) - started : now - started);
  const meta = PHASE_META[phase];
  const parts = answerParts(live, detail?.responseText ?? null);
  const streamingAnswer = phase === "running" && live.tokens.length > 0;
  const announcement =
    phase === "paused"
      ? "Paused. Your review is needed."
      : phase === "completed"
        ? `Done. ${live.citations.length} sources.`
        : phase === "failed"
          ? "The turn did not finish."
          : phase === "running"
            ? "Working."
            : "Connecting.";

  return (
    <div className="flex flex-col gap-6">
      <p className="sr-only" aria-live="polite" role="status">
        {announcement}
      </p>

      <Card className="gap-4">
        <CardHeader className="gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-3">
              <Badge variant="outline" className={cn("gap-1.5 px-2.5 py-1 text-sm", meta.style)}>
                <meta.icon className={cn("size-4", meta.spin && "animate-spin")} aria-hidden />
                {meta.label}
              </Badge>
              <span className="font-mono text-sm text-muted-foreground tabular-nums" aria-label="Elapsed time" suppressHydrationWarning>
                {formatDuration(runningElapsed)}
              </span>
              <ConnectionPill live={live} />
            </div>
            <div className="flex items-center gap-3 text-sm text-muted-foreground">
              <span>
                {live.workerOrder.length} {live.workerOrder.length === 1 ? "specialist" : "specialists"}
              </span>
              <span aria-hidden>·</span>
              <span>
                {live.citations.length} {live.citations.length === 1 ? "source" : "sources"}
              </span>
              <span aria-hidden>·</span>
              <span className="capitalize">{channel}</span>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          <PipelineTracker live={live} />
        </CardContent>
      </Card>

      {live.connection === "error" ? (
        <Alert variant="destructive">
          <WifiOff className="size-4" aria-hidden />
          <AlertTitle>Lost the live connection</AlertTitle>
          <AlertDescription className="flex flex-col gap-2">
            <p>
              {live.connectionError?.code === "not_authenticated" || live.connectionError?.code === "token_expired"
                ? "Your session ended. Sign in again to keep watching."
                : live.connectionError?.message ?? "The stream stopped answering. The turn keeps running on the server."}
            </p>
            <Button variant="outline" size="sm" className="w-fit" onClick={() => setSegment((value) => value + 1)}>
              <RefreshCw className="size-4" aria-hidden /> Reconnect
            </Button>
          </AlertDescription>
        </Alert>
      ) : null}

      {phase === "paused" && live.hitl ? (
        <Alert className="border-warning/50 bg-warning/10">
          <ShieldQuestion className="size-4 text-warning" aria-hidden />
          <AlertTitle>Your review is needed</AlertTitle>
          <AlertDescription className="flex flex-col gap-2">
            <p>KINSHIP prepared a cited answer for {subjectName}. It will not be sent until you decide.</p>
            <Button size="sm" className="w-fit" onClick={() => setDialogOpen(true)}>
              Review now
            </Button>
          </AlertDescription>
        </Alert>
      ) : null}

      {phase === "failed" ? (
        <Alert variant="destructive">
          <AlertTriangle className="size-4" aria-hidden />
          <AlertTitle>This turn did not finish</AlertTitle>
          <AlertDescription className="flex flex-col gap-2">
            <p>
              Nothing was sent. {live.done?.error?.code ? <span className="font-mono text-xs">({live.done.error.code})</span> : null}{" "}
              The steps that ran are recorded in the audit trail.
            </p>
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" size="sm" asChild>
                <Link href={`/subjects/${subjectId}/audit#turn-${turnId}`}>Open audit trail</Link>
              </Button>
              <Button variant="outline" size="sm" asChild>
                <Link href={`/subjects/${subjectId}`}>Start a new turn</Link>
              </Button>
            </div>
          </AlertDescription>
        </Alert>
      ) : null}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
        <section aria-labelledby="specialists" className="flex min-w-0 flex-col gap-4 lg:col-span-3">
          <div className="flex min-w-0 items-baseline justify-between gap-2">
            <h2 id="specialists" className="shrink-0 text-lg font-semibold">
              Specialists
            </h2>
            {detail?.planRationale ? <p className="min-w-0 truncate text-xs text-muted-foreground" title={detail.planRationale}>{detail.planRationale}</p> : null}
          </div>
          {live.workerOrder.length === 0 ? (
            phase === "running" || phase === "connecting" ? (
              <div className="flex flex-col gap-3" aria-hidden>
                <Skeleton className="h-40 w-full" />
                <p className="text-sm text-muted-foreground">Choosing which specialists to run.</p>
              </div>
            ) : (
              <p className="rounded-lg border border-dashed p-6 text-sm text-muted-foreground">
                No specialist workers ran for this turn. It may have been a reflection or an escalation.
              </p>
            )
          ) : (
            live.workerOrder.map((name) => {
              const worker = live.workers[name];
              return worker ? (
                <WorkerTraceCard
                  key={name}
                  live={worker}
                  detail={detail?.workers[name]}
                  subjectId={subjectId}
                  timeZone={timeZone}
                  now={now}
                />
              ) : null;
            })
          )}
        </section>

        <section aria-labelledby="answer" className="flex min-w-0 flex-col gap-4 lg:col-span-2">
          <Card className="lg:sticky lg:top-6">
            <CardHeader>
              <CardTitle>
                <h2 id="answer" className="text-lg">
                  Answer
                </h2>
              </CardTitle>
              <CardDescription>
                {phase === "paused"
                  ? "Held for your review."
                  : phase === "completed"
                    ? "Every statement links to its source."
                    : "Appears as it is written."}
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-6">
              <div aria-live="off" aria-busy={streamingAnswer}>
                {parts.length > 0 ? (
                  <Answer parts={parts} subjectId={subjectId} timeZone={timeZone} streaming={streamingAnswer} />
                ) : phase === "failed" ? (
                  <p className="text-sm text-muted-foreground">No answer was produced.</p>
                ) : phase === "paused" ? (
                  <p className="text-sm text-muted-foreground">The answer is shown in the review dialog.</p>
                ) : (
                  <div className="flex flex-col gap-2" aria-hidden>
                    <Skeleton className="h-4 w-full" />
                    <Skeleton className="h-4 w-11/12" />
                    <Skeleton className="h-4 w-2/3" />
                  </div>
                )}
              </div>
              {live.citations.length > 0 ? (
                <div>
                  <h3 className="mb-2 text-sm font-semibold">Sources</h3>
                  <SourceList citations={live.citations} subjectId={subjectId} timeZone={timeZone} />
                </div>
              ) : null}
              {live.resolutions.length > 0 ? (
                <div className="rounded-md border p-3 text-sm">
                  {live.resolutions.map((resolution) => (
                    <p key={resolution.decisionId}>
                      Reviewed: <span className="font-medium">{humanize(resolution.option)}</span> by {resolution.decidedBy}
                    </p>
                  ))}
                </div>
              ) : null}
              {phase === "completed" ? (
                <Button variant="outline" asChild>
                  <Link href={`/subjects/${subjectId}/audit#turn-${turnId}`}>See the full reasoning trace</Link>
                </Button>
              ) : null}
            </CardContent>
          </Card>
        </section>
      </div>

      <EventLog live={live} />

      {live.hitl ? (
        <HITLDialog
          open={dialogOpen}
          onOpenChange={setDialogOpen}
          hitl={live.hitl}
          turnId={turnId}
          subjectId={subjectId}
          timeZone={timeZone}
          onResolved={onResolved}
        />
      ) : null}
    </div>
  );
}
