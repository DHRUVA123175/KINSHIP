/**
 * Reading `reflection_recorded` payloads (kinship/skeleton/nodes/reflector.py `DriftReport`).
 * Classifications are computed deterministically by the backend; this module only groups them
 * into the weekly brief shape from the caregiver persona: trending, stable, not enough data.
 */
import { z } from "zod";

import { citationSchema, type Reflection } from "@/lib/api";

export const CLASSIFICATIONS = ["RULE_BREACH", "SIGNAL", "WATCH", "NOISE", "INSUFFICIENT_DATA"] as const;
export type Classification = (typeof CLASSIFICATIONS)[number];

const findingSchema = z.object({
  metric: z.string(),
  classification: z.enum(CLASSIFICATIONS),
  z: z.number().nullable(),
  slope_per_week: z.number().nullable(),
  rate_ratio: z.number().nullable(),
  explanation: z.object({ text: z.string(), citations: z.array(citationSchema) }).nullable(),
  evidence: z.array(citationSchema),
});
export type Finding = z.infer<typeof findingSchema>;

const payloadSchema = z.object({
  report: z.object({
    window_start: z.string(),
    window_end: z.string(),
    findings: z.array(findingSchema),
    route: z.string(),
  }),
  episodic_count: z.number().optional(),
});

export type ParsedReflection = {
  id: string;
  recordedAt: string;
  windowStart: string;
  windowEnd: string;
  route: string;
  findings: Finding[];
  trending: Finding[];
  stable: Finding[];
  insufficient: Finding[];
  citations: Reflection["citations"];
};

export function parseReflection(reflection: Reflection): ParsedReflection | null {
  const parsed = payloadSchema.safeParse(reflection.report);
  if (!parsed.success) return null;
  const { report } = parsed.data;
  const by = (...kinds: Classification[]) => report.findings.filter((f) => kinds.includes(f.classification));
  return {
    id: reflection.reflection_id,
    recordedAt: reflection.recorded_at,
    windowStart: report.window_start,
    windowEnd: report.window_end,
    route: report.route,
    findings: report.findings,
    trending: by("RULE_BREACH", "SIGNAL", "WATCH"),
    stable: by("NOISE"),
    insufficient: by("INSUFFICIENT_DATA"),
    citations: reflection.citations,
  };
}

export type TrendPoint = { at: string; label: string } & Record<string, number | string | null>;

/** One row per reflection (oldest first) with each metric's z-score, for the trend chart. */
export function trendSeries(reflections: ParsedReflection[]): { metrics: string[]; points: TrendPoint[] } {
  const metrics = Array.from(
    new Set(reflections.flatMap((r) => r.findings.filter((f) => f.z !== null).map((f) => f.metric))),
  ).slice(0, 5);
  const points = [...reflections]
    .sort((a, b) => a.windowEnd.localeCompare(b.windowEnd))
    .map((reflection) => {
      const point: TrendPoint = { at: reflection.windowEnd, label: reflection.windowEnd.slice(0, 10) };
      for (const metric of metrics) {
        point[metric] = reflection.findings.find((f) => f.metric === metric)?.z ?? null;
      }
      return point;
    });
  return { metrics, points };
}
