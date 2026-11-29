/** Live turn page: server-checked access and context, then the streaming LiveTurnViewer island. */
import { dehydrate, HydrationBoundary } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { AppShell } from "@/components/AppShell";
import { ChannelIndicator } from "@/components/ChannelIndicator";
import { LiveTurnViewer } from "@/components/LiveTurnViewer";
import { PageHeader } from "@/components/PageHeader";
import { ApiRequestError } from "@/lib/api";
import { subjectQuery, turnAuditQuery } from "@/lib/queries";
import { getServerContext } from "@/lib/server-api";
import { displayName } from "@/lib/subject";
import { formatDateTime, shortId } from "@/lib/utils";

export const metadata: Metadata = { title: "Live turn", robots: { index: false } };

export default async function TurnPage(props: PageProps<"/subjects/[id]/turns/[turnId]">) {
  const { id, turnId } = await props.params;
  const { user, api, queryClient } = await getServerContext();
  let subject;
  let audit;
  try {
    [subject, audit] = await Promise.all([
      queryClient.fetchQuery(subjectQuery(api, id)),
      queryClient.fetchQuery(turnAuditQuery(api, turnId)),
    ]);
  } catch (error) {
    if (error instanceof ApiRequestError && (error.status === 404 || error.status === 422)) notFound();
    throw error;
  }
  if (audit.turn.subject_id !== subject.subject_id) notFound();
  const name = displayName(subject);

  return (
    <AppShell user={user}>
      <Link
        href={`/subjects/${subject.subject_id}`}
        className="mb-4 inline-flex min-h-11 items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="size-4" aria-hidden /> {name}
      </Link>
      <PageHeader
        eyebrow={
          <span className="flex flex-wrap items-center gap-2">
            Turn {shortId(turnId)} · started {formatDateTime(audit.turn.created_at, subject.timezone)}
            <ChannelIndicator channel={audit.turn.channel} origin={audit.turn.origin} />
          </span>
        }
        title={`Working on ${name}`}
      />
      <HydrationBoundary state={dehydrate(queryClient)}>
        <LiveTurnViewer
          turnId={turnId}
          subjectId={subject.subject_id}
          subjectName={name}
          timeZone={subject.timezone}
          channel={audit.turn.channel}
          createdAt={audit.turn.created_at}
        />
      </HydrationBoundary>
    </AppShell>
  );
}
