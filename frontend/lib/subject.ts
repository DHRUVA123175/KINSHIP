/**
 * Reading the free-form subject profile written by the subject form.
 *
 * The backend stores `profile` as JSON; these helpers read the keys this frontend writes
 * (`preferred_name`, `relationship`, `medications`, `discharge`) with zod so unexpected shapes are
 * ignored rather than rendered.
 */
import { z } from "zod";

import type { AppId, EscalationLevel, JsonObject, Subject, SubjectSummary } from "@/lib/api";
import { shortId } from "@/lib/utils";

export const medicationSchema = z.object({
  name: z.string().trim().min(1).max(120),
  dose: z.string().trim().max(80).optional().default(""),
  schedule: z.string().trim().max(120).optional().default(""),
});
export type Medication = z.infer<typeof medicationSchema>;

const dischargeSchema = z.object({
  date: z.string().optional().default(""),
  facility: z.string().optional().default(""),
});

export function profileString(profile: JsonObject, key: string): string | null {
  const value = profile[key];
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

export function medicationsOf(profile: JsonObject): Medication[] {
  const parsed = z.array(medicationSchema).safeParse(profile.medications);
  return parsed.success ? parsed.data : [];
}

export function dischargeOf(profile: JsonObject): { date: string; facility: string } | null {
  const parsed = dischargeSchema.safeParse(profile.discharge);
  return parsed.success && (parsed.data.date || parsed.data.facility) ? parsed.data : null;
}

export const APP_LABELS: Record<AppId, { short: string; long: string }> = {
  a_family_caregiver: { short: "Family care", long: "Family caregiver copilot" },
  b_post_discharge: { short: "Post-discharge", long: "Post-discharge navigator" },
};

export function appLabel(appId: string): string {
  return appId in APP_LABELS ? APP_LABELS[appId as AppId].short : appId;
}

/** The name the caregiver chose, or a stable short reference when none was given. */
export function displayName(subject: Pick<Subject, "subject_id" | "profile"> | SubjectSummary): string {
  const name = "profile" in subject ? profileString(subject.profile, "preferred_name") : null;
  return name ?? `Person ${shortId(subject.subject_id)}`;
}

export const LEVEL_ORDER: Record<EscalationLevel, number> = {
  emergency: 4,
  urgent: 3,
  routine: 2,
  monitor: 1,
  none: 0,
};

export const LEVEL_LABELS: Record<EscalationLevel, string> = {
  emergency: "Emergency",
  urgent: "Same day",
  routine: "Within days",
  monitor: "Monitor",
  none: "None",
};
