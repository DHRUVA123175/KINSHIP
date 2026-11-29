"use client";

/**
 * A clickable citation. Opens a sheet that resolves the source through the backend (scoped to
 * this person): the recorded event, the tool call with its input and output, or the reviewed
 * knowledge-base document. An unresolvable citation says so plainly.
 */
import { useQuery } from "@tanstack/react-query";
import { BookOpen, ExternalLink, FileText, Loader2, Wrench } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { browserApi, type CitationResolved, type CitationSource, type JsonValue } from "@/lib/api";
import { citationCode, parseDocumentRef, SOURCE_LABELS } from "@/lib/citations";
import { citationQuery } from "@/lib/queries";
import { cn, formatDateTime, formatDuration, humanize } from "@/lib/utils";

const SOURCE_ICON = { event: FileText, tool_call: Wrench, document: BookOpen } as const;

export type CitationLike = {
  source: CitationSource;
  ref: string;
  code?: string;
  quote?: string | null;
  locator?: string | null;
};

function Pre({ value }: { value: JsonValue | string }) {
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  return (
    <pre className="max-h-80 overflow-auto rounded-md bg-muted p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap break-words">
      {text}
    </pre>
  );
}

function Resolved({ data, subjectId, timeZone }: { data: CitationResolved; subjectId: string; timeZone: string }) {
  if (!data.found) {
    return (
      <p className="text-sm text-muted-foreground">
        {data.source === "tool_call"
          ? "This tool record is no longer held in memory (it is kept only while the service runs). The turn's audit trail still lists the call."
          : "This source could not be found for this person."}
      </p>
    );
  }
  if (data.event) {
    const event = data.event;
    return (
      <div className="flex flex-col gap-3 text-sm">
        <dl className="grid grid-cols-[7rem_1fr] gap-y-1">
          <dt className="text-muted-foreground">Type</dt>
          <dd>{humanize(event.event_type)}</dd>
          <dt className="text-muted-foreground">When</dt>
          <dd>{formatDateTime(event.timestamp, timeZone)}</dd>
          <dt className="text-muted-foreground">Recorded by</dt>
          <dd>
            {humanize(event.source_kind)}: {event.source_name}
          </dd>
          <dt className="text-muted-foreground">Sequence</dt>
          <dd className="font-mono">#{event.seq}</dd>
        </dl>
        <Pre value={event.payload} />
        <Link
          href={`/subjects/${subjectId}/audit#event-${event.event_id}`}
          className="inline-flex items-center gap-1 font-medium text-primary underline-offset-4 hover:underline"
        >
          Open in audit trail <ExternalLink className="size-3" aria-hidden />
        </Link>
      </div>
    );
  }
  if (data.tool_call) {
    const call = data.tool_call;
    const ms = new Date(call.finished_at).getTime() - new Date(call.started_at).getTime();
    return (
      <div className="flex flex-col gap-3 text-sm">
        <dl className="grid grid-cols-[7rem_1fr] gap-y-1">
          <dt className="text-muted-foreground">Tool</dt>
          <dd className="font-mono">{call.tool}</dd>
          <dt className="text-muted-foreground">Status</dt>
          <dd>{humanize(call.status)}</dd>
          <dt className="text-muted-foreground">Took</dt>
          <dd>{formatDuration(ms)}</dd>
          <dt className="text-muted-foreground">When</dt>
          <dd>{formatDateTime(call.started_at, timeZone)}</dd>
        </dl>
        <h3 className="font-medium">Input</h3>
        <Pre value={call.input} />
        <h3 className="font-medium">Output</h3>
        <Pre value={call.output ?? "none"} />
        {call.error ? <p className="text-destructive">{call.error}</p> : null}
      </div>
    );
  }
  if (data.document) {
    const doc = data.document;
    return (
      <div className="flex flex-col gap-3 text-sm">
        <dl className="grid grid-cols-[7rem_1fr] gap-y-1">
          <dt className="text-muted-foreground">Document</dt>
          <dd className="font-mono break-all">{doc.path}</dd>
          <dt className="text-muted-foreground">Version</dt>
          <dd className="font-mono">{doc.version}</dd>
          {doc.anchor ? (
            <>
              <dt className="text-muted-foreground">Section</dt>
              <dd className="font-mono">#{doc.anchor}</dd>
            </>
          ) : null}
        </dl>
        <Pre value={doc.content} />
        {doc.truncated ? <p className="text-xs text-muted-foreground">Showing the first part of the document.</p> : null}
      </div>
    );
  }
  return null;
}

export function CitationChip({
  subjectId,
  citation,
  label,
  timeZone = "UTC",
  className,
}: {
  subjectId: string;
  citation: CitationLike;
  label?: string;
  timeZone?: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const code = citation.code ?? citationCode(citation.ref);
  const query = useQuery({ ...citationQuery(browserApi, subjectId, citation.source, citation.ref), enabled: open });
  const Icon = SOURCE_ICON[citation.source];
  const document = citation.source === "document" ? parseDocumentRef(citation.ref) : null;
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <button
          type="button"
          className={cn(
            "inline-flex h-6 items-center gap-1 rounded-md border border-primary/30 bg-primary/5 px-1.5 align-baseline font-mono text-xs font-medium text-primary",
            "transition-colors hover:bg-primary/15 focus-visible:ring-2 focus-visible:ring-ring",
            className,
          )}
          aria-label={`Source ${label ?? code}: ${SOURCE_LABELS[citation.source]}. Open details.`}
        >
          <Icon className="size-3" aria-hidden />
          {label ?? code}
        </button>
      </SheetTrigger>
      <SheetContent className="w-full overflow-y-auto sm:max-w-lg">
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2">
            <Icon className="size-4 text-primary" aria-hidden />
            {SOURCE_LABELS[citation.source]}
            <Badge variant="outline" className="font-mono">
              {code}
            </Badge>
          </SheetTitle>
          <SheetDescription className="break-all font-mono text-xs">
            {document ? `${document.path}@${document.version}${document.anchor ? `#${document.anchor}` : ""}` : citation.ref}
          </SheetDescription>
        </SheetHeader>
        <div className="flex flex-col gap-4 px-4 pb-6">
          {citation.quote ? (
            <blockquote className="border-l-2 border-primary pl-3 text-sm italic">{citation.quote}</blockquote>
          ) : null}
          {query.isPending ? (
            <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
              <Loader2 className="size-4 animate-spin" aria-hidden /> Opening the source
            </p>
          ) : query.isError ? (
            <p className="text-sm text-destructive" role="alert">
              Could not open this source.{" "}
              <button type="button" className="underline underline-offset-4" onClick={() => void query.refetch()}>
                Try again
              </button>
            </p>
          ) : (
            <Resolved data={query.data} subjectId={subjectId} timeZone={timeZone} />
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
