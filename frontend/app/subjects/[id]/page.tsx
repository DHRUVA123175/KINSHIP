/**
 * Person overview (Server Component): ask a question, open items, medications, care plan,
 * recent turns, and recent events. Client islands (ask form, edit sheet, citation chips) start
 * from the server-fetched TanStack Query cache.
 */
import { dehydrate, HydrationBoundary } from "@tanstack/react-query";
import { Activity, ClipboardList, Flag, History, Pill, TrendingUp } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { AppShell } from "@/components/AppShell";
import { LevelBadge, TurnStatusBadge } from "@/components/Badges";
import { ChannelIndicator } from "@/components/ChannelIndicator";
import { CitationChip } from "@/components/CitationChip";
import { DischargeNoteForm } from "@/components/DischargeNoteForm";
import { EditSubjectSheet } from "@/components/EditSubjectSheet";
import { JsonView } from "@/components/JsonView";
import { PageHeader } from "@/components/PageHeader";
import { StartTurnForm } from "@/components/StartTurnForm";
import { SubjectNav } from "@/components/SubjectNav";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiRequestError, type AppId, type StoredEvent } from "@/lib/api";
import { recentEventsQuery, subjectQuery, turnsQuery } from "@/lib/queries";
import { getServerContext, requestTime } from "@/lib/server-api";
import { appLabel, dischargeOf, displayName, LEVEL_ORDER, medicationsOf, profileString } from "@/lib/subject";
import { formatDate, formatDateTime, formatRelative, humanize } from "@/lib/utils";

export const metadata: Metadata = { title: "Person", robots: { index: false } };

const HIDDEN_PROFILE_KEYS = new Set(["preferred_name", "relationship", "medications", "discharge", "synthetic"]);

function eventChannel(event: StoredEvent): string | null {
  const channel = event.payload.channel;
  return typeof channel === "string" ? channel : null;
}

function Section({ id, icon: Icon, title, description, children }: {
  id: string;
  icon: typeof Flag;
  title: string;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <section aria-labelledby={id}>
      <Card>
        <CardHeader>
          <CardTitle>
            <h2 id={id} className="flex items-center gap-2 text-lg">
              <Icon className="size-4 text-primary" aria-hidden /> {title}
            </h2>
          </CardTitle>
          {description ? <CardDescription>{description}</CardDescription> : null}
        </CardHeader>
        <CardContent>{children}</CardContent>
      </Card>
    </section>
  );
}

export default async function SubjectPage(props: PageProps<"/subjects/[id]">) {
  const { id } = await props.params;
  const { user, api, queryClient } = await getServerContext();
  let subject;
  try {
    subject = await queryClient.fetchQuery(subjectQuery(api, id));
  } catch (error) {
    if (error instanceof ApiRequestError && (error.status === 404 || error.status === 422)) notFound();
    throw error;
  }
  const [turns, recent] = await Promise.all([
    queryClient.fetchQuery(turnsQuery(api, id)),
    queryClient.fetchQuery(recentEventsQuery(api, id, 15)),
  ]);
  const now = requestTime();
  const name = displayName(subject);
  const relationship = profileString(subject.profile, "relationship");
  const medications = medicationsOf(subject.profile);
  const discharge = dischargeOf(subject.profile);
  const otherProfile = Object.fromEntries(
    Object.entries(subject.profile).filter(([key]) => !HIDDEN_PROFILE_KEYS.has(key)),
  );
  const flags = [...subject.open_flags].sort((a, b) => LEVEL_ORDER[b.level] - LEVEL_ORDER[a.level]);
  const appId: AppId = subject.app_id === "b_post_discharge" ? "b_post_discharge" : "a_family_caregiver";
  const driftProfile = subject.baseline.drift_profile;
  const events = [...recent.events].reverse();

  return (
    <AppShell user={user}>
      <PageHeader
        eyebrow={[appLabel(subject.app_id), relationship].filter(Boolean).join(" · ")}
        title={name}
        description={
          <span>
            Times shown in {subject.timezone.replaceAll("_", " ")}.{" "}
            {subject.last_reflected_at
              ? `Last reflection ${formatRelative(subject.last_reflected_at, now)}.`
              : "No reflection yet."}
          </span>
        }
        actions={<EditSubjectSheet subject={subject} />}
      />
      <SubjectNav subjectId={subject.subject_id} />

      <HydrationBoundary state={dehydrate(queryClient)}>
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="flex flex-col gap-6 lg:col-span-2">
            {appId === "b_post_discharge" ? (
              <Card>
                <CardContent>
                  <DischargeNoteForm subjectId={subject.subject_id} name={name} />
                </CardContent>
              </Card>
            ) : null}
            <Card>
              <CardContent>
                <StartTurnForm subjectId={subject.subject_id} appId={appId} name={name} />
              </CardContent>
            </Card>

            <Section id="open-items" icon={Flag} title="Open items" description="Most time-sensitive first, with their sources.">
              {flags.length === 0 ? (
                <p className="text-sm text-muted-foreground">No open items.</p>
              ) : (
                <ul className="divide-y">
                  {flags.map((flag) => (
                    <li key={flag.flag_id} className="flex flex-col gap-2 py-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <LevelBadge level={flag.level} />
                        <span className="font-medium">{humanize(flag.code)}</span>
                      </div>
                      <p className="text-sm text-muted-foreground">
                        Opened {formatDateTime(flag.opened_at, subject.timezone)}
                        {flag.review_by ? ` · review by ${formatDate(flag.review_by, subject.timezone)}` : ""}
                      </p>
                      <div className="flex flex-wrap gap-1.5" aria-label="Sources">
                        {flag.evidence.map((citation, index) => (
                          <CitationChip key={`${citation.ref}-${index}`} subjectId={subject.subject_id} citation={citation} timeZone={subject.timezone} />
                        ))}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Section>

            <Section id="recent-turns" icon={History} title="Recent turns">
              {turns.items.length === 0 ? (
                <p className="text-sm text-muted-foreground">No turns yet. Ask a question above to start one.</p>
              ) : (
                <ul className="flex flex-col gap-1">
                  {turns.items.slice(0, 8).map((turn) => (
                    <li key={turn.turn_id}>
                      <Link
                        href={`/subjects/${subject.subject_id}/turns/${turn.turn_id}`}
                        className="-mx-2 flex flex-wrap items-center gap-3 rounded-md px-2 py-2 hover:bg-accent"
                      >
                        <TurnStatusBadge status={turn.status} />
                        <ChannelIndicator channel={turn.channel} origin={turn.origin} />
                        <time dateTime={turn.created_at} className="ml-auto text-sm text-muted-foreground">
                          {formatDateTime(turn.created_at, subject.timezone)}
                        </time>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Section>

            <Section id="recent-events" icon={Activity} title="Recent events" description="The latest entries in the event log.">
              {events.length === 0 ? (
                <p className="text-sm text-muted-foreground">No events yet.</p>
              ) : (
                <ol className="relative flex flex-col gap-3 border-l pl-4">
                  {events.map((event) => {
                    const channel = eventChannel(event);
                    return (
                      <li key={event.event_id} className="relative">
                        <span aria-hidden className="absolute top-1.5 -left-[1.3rem] size-2 rounded-full bg-primary/60" />
                        <Link href={`/subjects/${subject.subject_id}/audit#event-${event.event_id}`} className="font-medium hover:underline">
                          {humanize(event.event_type)}
                        </Link>
                        <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                          <time dateTime={event.timestamp}>{formatDateTime(event.timestamp, subject.timezone)}</time>
                          <span>· {event.source_name}</span>
                          {channel ? <ChannelIndicator channel={channel} compact /> : null}
                          {event.citations.length ? <span>· {event.citations.length} sources</span> : null}
                        </p>
                      </li>
                    );
                  })}
                </ol>
              )}
              <Link href={`/subjects/${subject.subject_id}/audit`} className="mt-4 inline-block text-sm font-medium text-primary hover:underline">
                Open the full audit trail
              </Link>
            </Section>
          </div>

          <div className="flex flex-col gap-6">
            <Section id="medications" icon={Pill} title="Medications" description="As entered by you.">
              {medications.length === 0 ? (
                <p className="text-sm text-muted-foreground">No medications listed. Add them with Edit.</p>
              ) : (
                <ul className="divide-y">
                  {medications.map((med, index) => (
                    <li key={`${med.name}-${index}`} className="py-2">
                      <p className="font-medium">{med.name}</p>
                      <p className="text-sm text-muted-foreground">{[med.dose, med.schedule].filter(Boolean).join(" · ") || "No dose or schedule entered"}</p>
                    </li>
                  ))}
                </ul>
              )}
            </Section>

            <Section id="care-plan" icon={ClipboardList} title="Care plan">
              {Object.keys(subject.current_plan).length === 0 ? (
                <p className="text-sm text-muted-foreground">No care plan recorded yet. Plans appear here as turns produce them.</p>
              ) : (
                <JsonView value={subject.current_plan} />
              )}
              {discharge ? (
                <div className="mt-4 border-t pt-4 text-sm">
                  <p className="font-medium">Discharge</p>
                  <p className="text-muted-foreground">{[discharge.date, discharge.facility].filter(Boolean).join(" · ")}</p>
                </div>
              ) : null}
              {Object.keys(otherProfile).length > 0 ? (
                <div className="mt-4 border-t pt-4">
                  <JsonView value={otherProfile} />
                </div>
              ) : null}
            </Section>

            <Section id="trends" icon={TrendingUp} title="Trends">
              {driftProfile ? (
                <p className="text-sm text-muted-foreground">
                  A drift profile from the latest reflection is on file.{" "}
                  <Link href={`/subjects/${subject.subject_id}/reflections`} className="font-medium text-primary hover:underline">
                    See reflections
                  </Link>
                </p>
              ) : (
                <p className="text-sm text-muted-foreground">Trends appear after the first weekly reflection.</p>
              )}
            </Section>

            <Section id="contacts" icon={Activity} title="Channels">
              {subject.contact_channels.length === 0 ? (
                <p className="text-sm text-muted-foreground">Web only. Add a phone number with Edit to receive SMS, WhatsApp, or USSD.</p>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {subject.contact_channels.map((channel) => (
                    <ChannelIndicator key={channel} channel={channel} />
                  ))}
                </div>
              )}
            </Section>
          </div>
        </div>
      </HydrationBoundary>
    </AppShell>
  );
}
