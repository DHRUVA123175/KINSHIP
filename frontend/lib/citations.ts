/**
 * Citation helpers shared by the live viewer, flags, reflections, and the audit trail.
 *
 * `citationCode` reproduces kinship/skeleton/nodes/citation_builder.py `citation_code` so a chip
 * shows the same short reference ("K871") that appears in SMS, USSD, and rendered text.
 */
import type { CitationSource } from "@/lib/api";

export function citationCode(ref: string): string {
  let sum = 0;
  for (const byte of new TextEncoder().encode(ref)) sum += byte;
  return `K${(sum % 4095).toString(16).toUpperCase().padStart(3, "0")}`;
}

export const SOURCE_LABELS: Record<CitationSource, string> = {
  event: "Recorded event",
  tool_call: "Tool lookup",
  document: "Reviewed guideline",
};

export type DocumentRef = { appId: string; path: string; version: string; anchor: string | null };

export function parseDocumentRef(ref: string): DocumentRef | null {
  const match = /^kb:\/\/([^/]+)\/(.+)@([^#@]+)(?:#(.+))?$/.exec(ref);
  if (!match) return null;
  const [, appId = "", path = "", version = "", anchor] = match;
  return { appId, path, version, anchor: anchor ?? null };
}

/** Split rendered text on "[K1A2]" reference codes, keeping the codes as separate parts. */
export function splitReferenceCodes(text: string): ({ kind: "text"; text: string } | { kind: "code"; code: string })[] {
  const parts: ({ kind: "text"; text: string } | { kind: "code"; code: string })[] = [];
  const pattern = /\[(K[0-9A-F]{3})\]/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    const index = match.index;
    if (index > last) parts.push({ kind: "text", text: text.slice(last, index) });
    parts.push({ kind: "code", code: match[1] ?? "" });
    last = index + match[0].length;
  }
  if (last < text.length) parts.push({ kind: "text", text: text.slice(last) });
  return parts;
}
