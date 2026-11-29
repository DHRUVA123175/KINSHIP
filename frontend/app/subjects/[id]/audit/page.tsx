/** Audit trail page: server-prefetched first page of events, explored in AuditTrailViewer. */
import { dehydrate, HydrationBoundary } from "@tanstack/react-query";
import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AppShell } from "@/components/AppShell";
import { AuditTrailViewer } from "@/components/AuditTrailViewer";
import { PageHeader } from "@/components/PageHeader";
import { SubjectNav } from "@/components/SubjectNav";
import { ApiRequestError } from "@/lib/api";
import { auditInfiniteQuery, subjectQuery, turnsQuery } from "@/lib/queries";
import { getServerContext } from "@/lib/server-api";
import { displayName } from "@/lib/subject";

export const metadata: Metadata = { title: "Audit trail", robots: { index: false } };

export default async function AuditPage(props: PageProps<"/subjects/[id]/audit">) {
  const { id } = await props.params;
  const { user, api, queryClient } = await getServerContext();
  let subject;
  let turns;
  try {
    [subject, turns] = await Promise.all([
      queryClient.fetchQuery(subjectQuery(api, id)),
      queryClient.fetchQuery(turnsQuery(api, id)),
      queryClient.prefetchInfiniteQuery(auditInfiniteQuery(api, id)),
    ]);
  } catch (error) {
    if (error instanceof ApiRequestError && (error.status === 404 || error.status === 422)) notFound();
    throw error;
  }
  return (
    <AppShell user={user}>
      <PageHeader
        eyebrow={displayName(subject)}
        title="Audit trail"
        description="Every input, plan, tool call, model exchange, verification, decision, and delivery, in order."
      />
      <SubjectNav subjectId={subject.subject_id} />
      <HydrationBoundary state={dehydrate(queryClient)}>
        <AuditTrailViewer subjectId={subject.subject_id} timeZone={subject.timezone} turns={turns.items} />
      </HydrationBoundary>
    </AppShell>
  );
}
