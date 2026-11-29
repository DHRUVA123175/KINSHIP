"use client";

/**
 * Weekly reflection archive: a trend chart of each metric's change score across reflections, then
 * one brief per reflection in the persona shape (summary, trending, stable, not enough data,
 * sources). Every finding links to the events it was computed from.
 */
import { CalendarRange, LineChart as LineChartIcon } from "lucide-react";
import { useState } from "react";
import { CartesianGrid, Line, LineChart, XAxis, YAxis } from "recharts";

import { CitationChip } from "@/components/CitationChip";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ChartContainer, ChartLegend, ChartLegendContent, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { trendSeries, type Classification, type Finding, type ParsedReflection } from "@/lib/reflections";
import { cn, formatDate, humanize } from "@/lib/utils";

const CLASS_META: Record<Classification, { label: string; style: string }> = {
  RULE_BREACH: { label: "Past a plan threshold", style: "border-level-urgent/40 bg-level-urgent/10 text-level-urgent" },
  SIGNAL: { label: "Clear change", style: "border-level-routine/40 bg-level-routine/10 text-level-routine" },
  WATCH: { label: "Worth watching", style: "border-level-monitor/40 bg-level-monitor/10 text-level-monitor" },
  NOISE: { label: "Stable", style: "border-success/40 bg-success/10 text-success" },
  INSUFFICIENT_DATA: { label: "Not enough data", style: "text-muted-foreground" },
};

const ROUTE_LABEL: Record<string, string> = { surface: "Shared in brief", act: "Action planned", escalate: "Sent for review" };

function fmt(value: number | null, digits = 2): string {
  return value === null ? "n/a" : value.toFixed(digits);
}

function FindingRow({ finding, subjectId, timeZone }: { finding: Finding; subjectId: string; timeZone: string }) {
  const meta = CLASS_META[finding.classification];
  return (
    <li className="flex flex-col gap-2 rounded-md border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{humanize(finding.metric)}</span>
        <Badge variant="outline" className={meta.style}>
          {meta.label}
        </Badge>
      </div>
      {finding.z !== null ? (
        <dl className="grid grid-cols-3 gap-2 text-sm">
          <div>
            <dt className="text-xs text-muted-foreground">Change score</dt>
            <dd className="font-mono tabular-nums">{fmt(finding.z)}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Per week</dt>
            <dd className="font-mono tabular-nums">{fmt(finding.slope_per_week)}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Rate ratio</dt>
            <dd className="font-mono tabular-nums">{fmt(finding.rate_ratio)}</dd>
          </div>
        </dl>
      ) : null}
      {finding.explanation ? <p className="text-sm">{finding.explanation.text}</p> : null}
      <div className="flex flex-wrap gap-1.5" aria-label="Sources">
        {finding.evidence.slice(0, 12).map((citation, index) => (
          <CitationChip key={`${citation.ref}-${index}`} subjectId={subjectId} citation={citation} timeZone={timeZone} />
        ))}
        {finding.evidence.length > 12 ? (
          <span className="text-xs text-muted-foreground">and {finding.evidence.length - 12} more</span>
        ) : null}
      </div>
    </li>
  );
}

function summaryLine(reflection: ParsedReflection): string {
  const parts: string[] = [];
  if (reflection.trending.length) parts.push(`${reflection.trending.length} trending`);
  if (reflection.stable.length) parts.push(`${reflection.stable.length} stable`);
  if (reflection.insufficient.length) parts.push(`${reflection.insufficient.length} without enough data`);
  return parts.length ? `${parts.join(", ")}.` : "No measurements in this window.";
}

function ReflectionCard({ reflection, subjectId, timeZone }: { reflection: ParsedReflection; subjectId: string; timeZone: string }) {
  const [showSources, setShowSources] = useState(false);
  const headingId = `reflection-${reflection.id}`;
  return (
    <Card aria-labelledby={headingId}>
      <CardHeader className="gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>
            <h3 id={headingId} className="flex items-center gap-2 text-base">
              <CalendarRange className="size-4 text-primary" aria-hidden />
              {formatDate(reflection.windowStart, timeZone)} to {formatDate(reflection.windowEnd, timeZone)}
            </h3>
          </CardTitle>
          <Badge variant="secondary">{ROUTE_LABEL[reflection.route] ?? humanize(reflection.route)}</Badge>
        </div>
        <CardDescription>{summaryLine(reflection)}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        {reflection.trending.length > 0 ? (
          <section aria-label="Trending">
            <h4 className="mb-2 text-sm font-semibold">Trending</h4>
            <ul className="flex flex-col gap-2">
              {reflection.trending.map((finding) => (
                <FindingRow key={finding.metric} finding={finding} subjectId={subjectId} timeZone={timeZone} />
              ))}
            </ul>
          </section>
        ) : null}
        {reflection.stable.length > 0 ? (
          <section aria-label="Stable">
            <h4 className="mb-1 text-sm font-semibold">Stable</h4>
            <p className="text-sm text-muted-foreground">{reflection.stable.map((f) => humanize(f.metric)).join(", ")}.</p>
          </section>
        ) : null}
        {reflection.insufficient.length > 0 ? (
          <section aria-label="Not enough data">
            <h4 className="mb-2 text-sm font-semibold">Not enough data yet</h4>
            <ul className="flex flex-col gap-2">
              {reflection.insufficient.map((finding) => (
                <FindingRow key={finding.metric} finding={finding} subjectId={subjectId} timeZone={timeZone} />
              ))}
            </ul>
          </section>
        ) : null}
        {reflection.citations.length > 0 ? (
          <Collapsible open={showSources} onOpenChange={setShowSources}>
            <CollapsibleTrigger className="min-h-9 text-sm font-medium text-primary">
              {showSources ? "Hide" : "Show"} all {reflection.citations.length} sources
            </CollapsibleTrigger>
            <CollapsibleContent className="mt-2 flex flex-wrap gap-1.5">
              {reflection.citations.map((citation, index) => (
                <CitationChip key={`${citation.ref}-${index}`} subjectId={subjectId} citation={citation} timeZone={timeZone} />
              ))}
            </CollapsibleContent>
          </Collapsible>
        ) : null}
      </CardContent>
    </Card>
  );
}

function TrendChart({ reflections }: { reflections: ParsedReflection[] }) {
  const { metrics, points } = trendSeries(reflections);
  if (metrics.length === 0 || points.length < 2) {
    return (
      <p className="text-sm text-muted-foreground">
        The chart appears once two reflections have measured the same metric.
      </p>
    );
  }
  const config: ChartConfig = Object.fromEntries(
    metrics.map((metric, index) => [metric, { label: humanize(metric), color: `var(--chart-${(index % 5) + 1})` }]),
  );
  return (
    <figure>
      <ChartContainer config={config} className="aspect-auto h-64 w-full">
        <LineChart data={points} margin={{ left: 4, right: 12, top: 8 }} accessibilityLayer>
          <CartesianGrid vertical={false} />
          <XAxis dataKey="label" tickLine={false} axisLine={false} tickMargin={8} />
          <YAxis tickLine={false} axisLine={false} width={36} />
          <ChartTooltip content={<ChartTooltipContent />} />
          <ChartLegend content={<ChartLegendContent />} />
          {metrics.map((metric) => (
            <Line key={metric} dataKey={metric} type="monotone" stroke={`var(--color-${metric})`} strokeWidth={2} dot connectNulls />
          ))}
        </LineChart>
      </ChartContainer>
      <figcaption className="sr-only">
        Change score per metric for each reflection window:{" "}
        {points
          .map((point) => `${point.label}: ${metrics.map((m) => `${humanize(m)} ${point[m] ?? "n/a"}`).join(", ")}`)
          .join("; ")}
      </figcaption>
    </figure>
  );
}

export function ReflectionTimeline({
  reflections,
  subjectId,
  timeZone,
}: {
  reflections: ParsedReflection[];
  subjectId: string;
  timeZone: string;
}) {
  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader>
          <CardTitle>
            <h2 className="flex items-center gap-2 text-lg">
              <LineChartIcon className="size-4 text-primary" aria-hidden /> Trends across reflections
            </h2>
          </CardTitle>
          <CardDescription>
            How far each measurement moved from its own baseline. Zero means no change.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <TrendChart reflections={reflections} />
        </CardContent>
      </Card>
      <section aria-label="Reflections, newest first" className={cn("flex flex-col gap-4")}>
        {reflections.map((reflection) => (
          <ReflectionCard key={reflection.id} reflection={reflection} subjectId={subjectId} timeZone={timeZone} />
        ))}
      </section>
    </div>
  );
}
