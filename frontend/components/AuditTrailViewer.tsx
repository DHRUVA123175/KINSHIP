"use client";

/**
 * Audit trail: the subject's append-only event log as a collapsible tree.
 *
 * Level 1 groups events by the turn that wrote them (`correlation_id`); level 2 is each event;
 * level 3 is the event's reasoning detail: plan steps, worker claims with citations, every tool
 * call, every model exchange (prompts truncated by the backend), node spans, deliveries, and HITL
 * decisions. The hash chain can be verified on demand. Deep links (`#turn-<id>`, `#event-<id>`)
 * open and scroll to their target.
 */
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { ChevronRight, Filter, Fingerprint, Hash, Link2, Loader2, ShieldCheck, ShieldX } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { TurnStatusBadge } from "@/components/Badges";
import { ChannelIndicator } from "@/components/ChannelIndicator";
import { CitationChip } from "@/components/CitationChip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { browserApi, type JsonValue, type StoredEvent, type Turn } from "@/lib/api";
import { splitReferenceCodes } from "@/lib/citations";
import { auditInfiniteQuery, chainQuery } from "@/lib/queries";
import { readTurnDetail } from "@/lib/turn-audit";
import { cn, formatDateTime, formatDuration, humanize, shortId, truncate } from "@/lib/utils";

const PROMPT_PREVIEW = 800;

type Group = { key: string; turnId: string | null; events: StoredEvent[] };

function groupEvents(events: StoredEvent[]): Group[] {
  const groups = new Map<string, Group>();
  for (const event of events) {
    const key = event.correlation_id ?? "none";
    const group = groups.get(key) ?? { key, turnId: event.correlation_id, events: [] };
    group.events.push(event);
    groups.set(key, group);
  }
  return [...groups.values()].sort((a, b) => (b.events[0]?.seq ?? 0) - (a.events[0]?.seq ?? 0));
}

function Pre({ value }: { value: JsonValue | string }) {
  return (
    <pre className="max-h-72 overflow-auto rounded-md bg-muted p-3 font-mono text-xs whitespace-pre-wrap break-words">
      {typeof value === "string" ? value : JSON.stringify(value, null, 2)}
    </pre>
  );
}

function Label({ children }: { children: React.ReactNode }) {
  return <p className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">{children}</p>;
}

function WorkerResultDetail({ event, subjectId, timeZone }: { event: StoredEvent; subjectId: string; timeZone: string }) {
  const detail = readTurnDetail([event]);
  const worker = Object.values(detail.workers)[0];
  if (!worker) return <Pre value={event.payload} />;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm">
        {humanize(worker.worker)}, attempt {worker.attempt}: {humanize(worker.status)} in {formatDuration(worker.durationMs)},{" "}
        {worker.tokensUsed} tokens
      </p>
      <div>
        <Label>Claims</Label>
        <ul className="flex flex-col gap-2">
          {worker.claims.map((claim) => (
            <li key={claim.claim_id} className="rounded-md border p-2 text-sm">
              {claim.text}
              <span className="mt-1 flex flex-wrap gap-1">
                {claim.citations.map((citation, index) => (
                  <CitationChip key={`${citation.ref}-${index}`} subjectId={subjectId} citation={citation} timeZone={timeZone} />
                ))}
              </span>
            </li>
          ))}
        </ul>
      </div>
      <div>
        <Label>Tool calls ({worker.toolCalls.length})</Label>
        {worker.toolCalls.length === 0 ? (
          <p className="text-sm text-muted-foreground">None</p>
        ) : (
          <ul className="flex flex-col gap-1 text-sm">
            {worker.toolCalls.map((call) => (
              <li key={call.tool_call_id} className="flex flex-wrap items-center gap-2">
                <CitationChip subjectId={subjectId} citation={{ source: "tool_call", ref: call.tool_call_id }} label={call.tool} timeZone={timeZone} />
                <span className="text-muted-foreground">
                  {humanize(call.status)} · {formatDuration(call.duration_ms)}
                </span>
                {call.error ? <span className="text-destructive">{call.error}</span> : null}
              </li>
            ))}
          </ul>
        )}
      </div>
      <div>
        <Label>Model exchanges ({worker.llmExchanges.length})</Label>
        {worker.llmExchanges.length === 0 ? (
          <p className="text-sm text-muted-foreground">No model calls were recorded for this attempt.</p>
        ) : (
          worker.llmExchanges.map((exchange, index) => (
            <div key={index} className="mb-2 rounded-md border p-2 text-xs">
              <p className="mb-1 font-medium">
                {exchange.model} · {exchange.purpose}
                {exchange.temperature !== null && exchange.temperature !== undefined ? ` · temperature ${exchange.temperature}` : ""} ·{" "}
                {formatDuration(exchange.duration_ms)}
              </p>
              <p className="text-muted-foreground">Prompt (truncated)</p>
              <Pre value={truncate(exchange.prompt, PROMPT_PREVIEW)} />
              <p className="mt-1 text-muted-foreground">Response</p>
              <Pre value={truncate(exchange.response, PROMPT_PREVIEW)} />
            </div>
          ))
        )}
      </div>
      {worker.output ? (
        <div>
          <Label>Structured output</Label>
          <Pre value={worker.output as JsonValue} />
        </div>
      ) : null}
    </div>
  );
}

function RunCompletedDetail({ event }: { event: StoredEvent }) {
  const payload = event.payload;
  const spans = Array.isArray(payload.audit_spans) ? payload.audit_spans : [];
  const text = typeof payload.response_text === "string" ? payload.response_text : "";
  return (
    <div className="flex flex-col gap-3">
      {text ? (
        <div>
          <Label>Answer</Label>
          <p className="text-sm">
            {splitReferenceCodes(text).map((part, index) =>
              part.kind === "text" ? <span key={index}>{part.text}</span> : (
                <span key={index} className="font-mono text-xs text-primary">[{part.code}]</span>
              ),
            )}
          </p>
        </div>
      ) : null}
      <div>
        <Label>Node spans ({spans.length})</Label>
        <ol className="flex flex-wrap gap-1">
          {spans.map((span, index) => {
            const record = span && typeof span === "object" && !Array.isArray(span) ? span : {};
            return (
              <li key={index}>
                <Badge variant="outline" className="font-mono text-[0.7rem]">
                  {String(record.node ?? "node")}: {String(record.status ?? "")}
                </Badge>
              </li>
            );
          })}
        </ol>
      </div>
      {Array.isArray(payload.hitl_decisions) && payload.hitl_decisions.length > 0 ? (
        <div>
          <Label>Human decisions</Label>
          <Pre value={payload.hitl_decisions} />
        </div>
      ) : null}
      {Array.isArray(payload.deliveries) && payload.deliveries.length > 0 ? (
        <div>
          <Label>Deliveries</Label>
          <Pre value={payload.deliveries} />
        </div>
      ) : null}
    </div>
  );
}

function PlanDetail({ event }: { event: StoredEvent }) {
  const detail = readTurnDetail([event]);
  if (detail.steps.length === 0) return <Pre value={event.payload} />;
  return (
    <div className="flex flex-col gap-2">
      {detail.planRationale ? <p className="text-sm text-muted-foreground">{detail.planRationale}</p> : null}
      <ol className="flex flex-col gap-1 text-sm">
        {detail.steps.map((step) => (
          <li key={step.step_id} className="rounded-md border p-2">
            <span className="font-medium">{humanize(step.worker)}</span>: {step.goal}
          </li>
        ))}
      </ol>
    </div>
  );
}

function EventNode({
  event,
  subjectId,
  timeZone,
  defaultOpen,
}: {
  event: StoredEvent;
  subjectId: string;
  timeZone: string;
  defaultOpen: boolean;
}) {
  const [toggled, setOpen] = useState<boolean | null>(null);
  const open = toggled ?? defaultOpen;
  const channel = typeof event.payload.channel === "string" ? event.payload.channel : null;
  return (
    <li id={`event-${event.event_id}`} className="scroll-mt-20">
      <Collapsible open={open} onOpenChange={setOpen}>
        <CollapsibleTrigger className="flex min-h-11 w-full items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-accent">
          <ChevronRight className={cn("size-4 shrink-0 transition-transform", open && "rotate-90")} aria-hidden />
          <span className="w-10 shrink-0 font-mono text-xs text-muted-foreground">#{event.seq}</span>
          <span className="min-w-0 flex-1 truncate font-medium">{humanize(event.event_type)}</span>
          {channel ? <ChannelIndicator channel={channel} compact /> : null}
          {event.citations.length > 0 ? (
            <Badge variant="secondary" className="hidden sm:inline-flex">
              {event.citations.length} sources
            </Badge>
          ) : null}
          <time dateTime={event.timestamp} className="hidden shrink-0 text-xs text-muted-foreground sm:block">
            {formatDateTime(event.timestamp, timeZone)}
          </time>
        </CollapsibleTrigger>
        <CollapsibleContent className="ml-6 border-l pb-3 pl-4">
          <div className="flex flex-col gap-4 pt-2">
            <dl className="grid grid-cols-[6rem_1fr] gap-y-1 text-xs">
              <dt className="text-muted-foreground">Recorded</dt>
              <dd>{formatDateTime(event.recorded_at, timeZone)}</dd>
              <dt className="text-muted-foreground">Source</dt>
              <dd>
                {humanize(event.source_kind)}: {event.source_name}
              </dd>
              <dt className="flex items-center gap-1 text-muted-foreground">
                <Fingerprint className="size-3" aria-hidden /> Hash
              </dt>
              <dd className="truncate font-mono" title={event.hash}>
                {event.hash.slice(0, 16)}… after {event.prev_hash.slice(0, 8)}…
              </dd>
            </dl>
            {event.event_type === "worker_result_accepted" ? (
              <WorkerResultDetail event={event} subjectId={subjectId} timeZone={timeZone} />
            ) : event.event_type === "run_completed" ? (
              <RunCompletedDetail event={event} />
            ) : event.event_type === "plan_created" ? (
              <PlanDetail event={event} />
            ) : (
              <div>
                <Label>Payload</Label>
                <Pre value={event.payload} />
              </div>
            )}
            {event.citations.length > 0 && event.event_type !== "worker_result_accepted" ? (
              <div>
                <Label>Sources</Label>
                <div className="flex flex-wrap gap-1">
                  {event.citations.slice(0, 40).map((citation, index) => (
                    <CitationChip key={`${citation.ref}-${index}`} subjectId={subjectId} citation={citation} timeZone={timeZone} />
                  ))}
                </div>
              </div>
            ) : null}
          </div>
        </CollapsibleContent>
      </Collapsible>
    </li>
  );
}

function GroupNode({
  group,
  turn,
  subjectId,
  timeZone,
  defaultOpen,
  openEventId,
}: {
  group: Group;
  turn: Turn | undefined;
  subjectId: string;
  timeZone: string;
  defaultOpen: boolean;
  openEventId: string | null;
}) {
  const [toggled, setOpen] = useState<boolean | null>(null);
  const open = toggled ?? defaultOpen;
  const first = group.events[0];
  return (
    <li id={group.turnId ? `turn-${group.turnId}` : undefined} className="scroll-mt-20">
      <Collapsible open={open} onOpenChange={setOpen}>
        <div className="flex flex-wrap items-center gap-2 rounded-lg border bg-card p-2">
          <CollapsibleTrigger className="flex min-h-11 flex-1 items-center gap-2 rounded-md px-1 text-left">
            <ChevronRight className={cn("size-4 shrink-0 transition-transform", open && "rotate-90")} aria-hidden />
            <span className="font-semibold">{group.turnId ? `Turn ${shortId(group.turnId)}` : "Record changes"}</span>
            <span className="text-sm text-muted-foreground">
              {group.events.length} {group.events.length === 1 ? "event" : "events"}
              {first ? ` · ${formatDateTime(first.timestamp, timeZone)}` : ""}
            </span>
          </CollapsibleTrigger>
          {turn ? (
            <span className="flex items-center gap-2">
              <ChannelIndicator channel={turn.channel} origin={turn.origin} compact />
              <TurnStatusBadge status={turn.status} />
            </span>
          ) : null}
          {group.turnId && turn ? (
            <Button variant="ghost" size="sm" asChild>
              <Link href={`/subjects/${subjectId}/turns/${group.turnId}`}>
                <Link2 className="size-3.5" aria-hidden /> Viewer
              </Link>
            </Button>
          ) : null}
        </div>
        <CollapsibleContent>
          <ol className="mt-1 ml-3 flex flex-col border-l pl-2">
            {group.events.map((event) => (
              <EventNode
                key={event.event_id}
                event={event}
                subjectId={subjectId}
                timeZone={timeZone}
                defaultOpen={openEventId === event.event_id}
              />
            ))}
          </ol>
        </CollapsibleContent>
      </Collapsible>
    </li>
  );
}

function ChainCheck({ subjectId }: { subjectId: string }) {
  const [requested, setRequested] = useState(false);
  const chain = useQuery({ ...chainQuery(browserApi, subjectId), enabled: requested });
  const result = chain.data?.chain;
  return (
    <div className="flex flex-wrap items-center gap-3" role="status" aria-live="polite">
      <Button
        variant="outline"
        size="sm"
        onClick={() => (requested ? void chain.refetch() : setRequested(true))}
        disabled={chain.isFetching}
      >
        {chain.isFetching ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <Hash className="size-4" aria-hidden />}
        Verify hash chain
      </Button>
      {result ? (
        result.ok ? (
          <span className="flex items-center gap-1.5 text-sm text-success">
            <ShieldCheck className="size-4" aria-hidden /> Intact: {result.checked} events checked
          </span>
        ) : (
          <span className="flex items-center gap-1.5 text-sm text-destructive">
            <ShieldX className="size-4" aria-hidden /> Break found at event #{result.first_bad_seq}
          </span>
        )
      ) : chain.isError ? (
        <span className="text-sm text-destructive">Could not verify. Try again.</span>
      ) : null}
    </div>
  );
}

export function AuditTrailViewer({
  subjectId,
  timeZone,
  turns,
}: {
  subjectId: string;
  timeZone: string;
  turns: Turn[];
}) {
  const query = useInfiniteQuery(auditInfiniteQuery(browserApi, subjectId));
  const [typeFilter, setTypeFilter] = useState("all");
  const [hash, setHash] = useState<string>("");
  useEffect(() => {
    const read = () => setHash(window.location.hash.slice(1));
    read();
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);

  const events = useMemo(() => query.data?.pages.flatMap((page) => page.events) ?? [], [query.data]);
  const types = useMemo(() => Array.from(new Set(events.map((e) => e.event_type))).sort(), [events]);
  const filtered = typeFilter === "all" ? events : events.filter((e) => e.event_type === typeFilter);
  const groups = useMemo(() => groupEvents(filtered), [filtered]);
  const turnsById = useMemo(() => new Map(turns.map((t) => [t.turn_id, t])), [turns]);
  const targetEvent = hash.startsWith("event-") ? hash.slice("event-".length) : null;
  const targetTurn = hash.startsWith("turn-") ? hash.slice("turn-".length) : null;
  const targetGroup = targetEvent ? (events.find((e) => e.event_id === targetEvent)?.correlation_id ?? "none") : targetTurn;

  useEffect(() => {
    if (!hash || events.length === 0) return;
    const frame = requestAnimationFrame(() => document.getElementById(hash)?.scrollIntoView({ block: "start" }));
    return () => cancelAnimationFrame(frame);
  }, [hash, events.length]);

  return (
    <Card>
      <CardHeader className="gap-4">
        <CardTitle>
          <h2 className="text-lg">Reasoning trace</h2>
        </CardTitle>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <ChainCheck subjectId={subjectId} />
          <div className="flex items-center gap-2">
            <Filter className="size-4 text-muted-foreground" aria-hidden />
            <Select value={typeFilter} onValueChange={setTypeFilter}>
              <SelectTrigger className="w-56" aria-label="Filter by event type">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All event types</SelectItem>
                {types.map((type) => (
                  <SelectItem key={type} value={type}>
                    {humanize(type)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>
      </CardHeader>
      <CardContent>
        {query.isPending ? (
          <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
            <Loader2 className="size-4 animate-spin" aria-hidden /> Loading events
          </p>
        ) : query.isError ? (
          <p className="text-sm text-destructive" role="alert">
            Could not load the audit trail.{" "}
            <button type="button" className="underline" onClick={() => void query.refetch()}>
              Try again
            </button>
          </p>
        ) : (
          <>
            <p className="mb-3 text-sm text-muted-foreground">
              {events.length} events, newest turn first. Events are append-only and hash-chained.
            </p>
            <ol className="flex flex-col gap-2" aria-label="Turns and events">
              {groups.map((group, index) => (
                <GroupNode
                  key={group.key}
                  group={group}
                  turn={group.turnId ? turnsById.get(group.turnId) : undefined}
                  subjectId={subjectId}
                  timeZone={timeZone}
                  defaultOpen={targetGroup ? targetGroup === group.key : index === 0}
                  openEventId={targetEvent}
                />
              ))}
            </ol>
            {query.hasNextPage ? (
              <Button className="mt-4" variant="outline" onClick={() => void query.fetchNextPage()} disabled={query.isFetchingNextPage}>
                {query.isFetchingNextPage ? <Loader2 className="size-4 animate-spin" aria-hidden /> : null}
                Load older events
              </Button>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  );
}
