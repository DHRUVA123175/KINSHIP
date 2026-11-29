/** Reflection archive: server-fetched weekly drift reports rendered by ReflectionTimeline. */
import { Sparkles } from "lucide-react";
import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AppShell } from "@/components/AppShell";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { ReflectionTimeline } from "@/components/ReflectionTimeline";
import { SubjectNav } from "@/components/SubjectNav";
import { ApiRequestError } from "@/lib/api";
import { reflectionsQuery, subjectQuery } from "@/lib/queries";
import { parseReflection, type ParsedReflection } from "@/lib/reflections";
import { getServerContext } from "@/lib/server-api";
import { displayName } from "@/lib/subject";

export const metadata: Metadata = { title: "Reflections", robots: { index: false } };

export default async function ReflectionsPage(props: PageProps<"/subjects/[id]/reflections">) {
  const { id } = await props.params;
  const { user, api, queryClient } = await getServerContext();
  let subject;
  let list;
  try {
    [subject, list] = await Promise.all([
      queryClient.fetchQuery(subjectQuery(api, id)),
      queryClient.fetchQuery(reflectionsQuery(api, id)),
    ]);
  } catch (error) {
    if (error instanceof ApiRequestError && (error.status === 404 || error.status === 422)) notFound();
    throw error;
  }
  const reflections = list.items.map(parseReflection).filter((r): r is ParsedReflection => r !== null);
  const name = displayName(subject);
  return (
    <AppShell user={user}>
      <PageHeader
        eyebrow={name}
        title="Reflections"
        description="Each week KINSHIP compares recent measurements with the person's own baseline and writes a cited brief."
      />
      <SubjectNav subjectId={subject.subject_id} />
      {reflections.length === 0 ? (
        <EmptyState icon={Sparkles} title="No reflections yet">
          The first weekly reflection runs on schedule. Measurements logged before then make it more useful.
        </EmptyState>
      ) : (
        <ReflectionTimeline reflections={reflections} subjectId={subject.subject_id} timeZone={subject.timezone} />
      )}
    </AppShell>
  );
}
