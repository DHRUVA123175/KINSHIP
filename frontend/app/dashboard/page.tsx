/**
 * Dashboard (Server Component): the people the user cares for, what needs them, upcoming
 * deadlines (open items with a review-by date), and recent activity across all turns.
 */
import { Activity, CalendarClock, Flag, UserPlus, Users } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { AppShell } from "@/components/AppShell";
import { LevelBadge, TurnStatusBadge } from "@/components/Badges";
import { ChannelIndicator } from "@/components/ChannelIndicator";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { SubjectCard } from "@/components/SubjectCard";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { Flag as FlagRecord, Subject, Turn } from "@/lib/api";
import { subjectQuery, subjectsQuery, turnsQuery } from "@/lib/queries";
import { getServerContext, requestTime } from "@/lib/server-api";
import { displayName, LEVEL_ORDER } from "@/lib/subject";
import { formatDate, formatRelative, humanize } from "@/lib/utils";

export const metadata: Metadata = { title: "Dashboard", robots: { index: false } };

const DETAIL_LIMIT = 24;

type FlagRow = { flag: FlagRecord; subject: Subject };
type ActivityRow = { turn: Turn; subject: Subject };

export default async function DashboardPage() {
  const { user, api, queryClient } = await getServerContext();
  const now = requestTime();
  const list = await queryClient.fetchQuery(subjectsQuery(api));
  const summaries = list.items;
  const details = await Promise.all(
    summaries.slice(0, DETAIL_LIMIT).map(async (summary) => {
      const [subject, turns] = await Promise.allSettled([
        queryClient.fetchQuery(subjectQuery(api, summary.subject_id)),
        queryClient.fetchQuery(turnsQuery(api, summary.subject_id)),
      ]);
      return {
        summary,
        subject: subject.status === "fulfilled" ? subject.value : null,
        turns: turns.status === "fulfilled" ? turns.value.items : [],
      };
    }),
  );

  const flags: FlagRow[] = details
    .flatMap(({ subject }) => (subject ? subject.open_flags.map((flag) => ({ flag, subject })) : []))
    .sort((a, b) => LEVEL_ORDER[b.flag.level] - LEVEL_ORDER[a.flag.level] || a.flag.opened_at.localeCompare(b.flag.opened_at));
  const deadlines = flags
    .filter((row) => row.flag.review_by !== null)
    .sort((a, b) => (a.flag.review_by ?? "").localeCompare(b.flag.review_by ?? ""))
    .slice(0, 6);
  const activity: ActivityRow[] = details
    .flatMap(({ subject, turns }) => (subject ? turns.map((turn) => ({ turn, subject })) : []))
    .sort((a, b) => b.turn.created_at.localeCompare(a.turn.created_at))
    .slice(0, 8);
  const peopleWithFlags = new Set(flags.map((row) => row.subject.subject_id)).size;

  const headline =
    summaries.length === 0
      ? "Add the first person you care for to get started."
      : flags.length === 0
        ? "Nothing is waiting on you right now."
        : `${flags.length} open ${flags.length === 1 ? "item" : "items"} for ${peopleWithFlags} ${peopleWithFlags === 1 ? "person" : "people"}.`;

  return (
    <AppShell user={user}>
      <PageHeader
        eyebrow={user.name ? `Signed in as ${user.name}` : undefined}
        title="Today"
        description={headline}
        actions={
          <Button asChild>
            <Link href="/subjects/new">
              <UserPlus className="size-4" aria-hidden /> Add a person
            </Link>
          </Button>
        }
      />

      {summaries.length === 0 ? (
        <EmptyState
          icon={Users}
          title="No one here yet"
          action={
            <Button asChild>
              <Link href="/subjects/new">Add a person</Link>
            </Button>
          }
        >
          Add your parent, a relative, or a patient you follow. You choose what to share, and you can change it
          later.
        </EmptyState>
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="flex flex-col gap-6 lg:col-span-2">
            <section aria-labelledby="needs-you">
              <Card>
                <CardHeader>
                  <CardTitle>
                    <h2 id="needs-you" className="flex items-center gap-2 text-lg">
                      <Flag className="size-4 text-primary" aria-hidden /> What needs you
                    </h2>
                  </CardTitle>
                  <CardDescription>Open items, most time-sensitive first.</CardDescription>
                </CardHeader>
                <CardContent>
                  {flags.length === 0 ? (
                    <p className="text-sm text-muted-foreground">No open items.</p>
                  ) : (
                    <ul className="divide-y">
                      {flags.slice(0, 8).map(({ flag, subject }) => (
                        <li key={`${subject.subject_id}:${flag.flag_id}`} className="flex flex-wrap items-center gap-3 py-3">
                          <LevelBadge level={flag.level} />
                          <div className="min-w-0 flex-1">
                            <Link href={`/subjects/${subject.subject_id}`} className="font-medium hover:underline">
                              {displayName(subject)}
                            </Link>
                            <p className="text-sm text-muted-foreground">
                              {humanize(flag.code)} · opened {formatRelative(flag.opened_at, now)} ·{" "}
                              {flag.evidence.length} {flag.evidence.length === 1 ? "source" : "sources"}
                            </p>
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </CardContent>
              </Card>
            </section>

            <section aria-labelledby="people">
              <h2 id="people" className="mb-3 flex items-center gap-2 text-lg font-semibold">
                <Users className="size-4 text-primary" aria-hidden /> People
                <span className="text-sm font-normal text-muted-foreground">({summaries.length})</span>
              </h2>
              <div className="grid gap-4 sm:grid-cols-2">
                {details.map(({ summary, subject, turns }) => (
                  <SubjectCard key={summary.subject_id} summary={summary} subject={subject} latestTurn={turns[0] ?? null} now={now} />
                ))}
              </div>
              {summaries.length > DETAIL_LIMIT ? (
                <p className="mt-3 text-sm text-muted-foreground">
                  Showing the first {DETAIL_LIMIT} of {summaries.length} people.
                </p>
              ) : null}
            </section>
          </div>

          <div className="flex flex-col gap-6">
            <section aria-labelledby="deadlines">
              <Card>
                <CardHeader>
                  <CardTitle>
                    <h2 id="deadlines" className="flex items-center gap-2 text-lg">
                      <CalendarClock className="size-4 text-primary" aria-hidden /> Upcoming deadlines
                    </h2>
                  </CardTitle>
                  <CardDescription>Open items with a review-by date.</CardDescription>
                </CardHeader>
                <CardContent>
                  {deadlines.length === 0 ? (
                    <p className="text-sm text-muted-foreground">No dated items.</p>
                  ) : (
                    <ol className="flex flex-col gap-3">
                      {deadlines.map(({ flag, subject }) => (
                        <li key={`${subject.subject_id}:${flag.flag_id}`} className="flex flex-col gap-0.5">
                          <time dateTime={flag.review_by ?? undefined} className="text-sm font-medium">
                            {formatDate(flag.review_by ?? "", subject.timezone)} ({formatRelative(flag.review_by ?? "", now)})
                          </time>
                          <span className="text-sm text-muted-foreground">
                            <Link href={`/subjects/${subject.subject_id}`} className="hover:underline">
                              {displayName(subject)}
                            </Link>
                            : {humanize(flag.code)}
                          </span>
                        </li>
                      ))}
                    </ol>
                  )}
                </CardContent>
              </Card>
            </section>

            <section aria-labelledby="activity">
              <Card>
                <CardHeader>
                  <CardTitle>
                    <h2 id="activity" className="flex items-center gap-2 text-lg">
                      <Activity className="size-4 text-primary" aria-hidden /> Recent activity
                    </h2>
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  {activity.length === 0 ? (
                    <p className="text-sm text-muted-foreground">No turns yet.</p>
                  ) : (
                    <ul className="flex flex-col gap-3">
                      {activity.map(({ turn, subject }) => (
                        <li key={turn.turn_id}>
                          <Link
                            href={`/subjects/${subject.subject_id}/turns/${turn.turn_id}`}
                            className="flex flex-col gap-1 rounded-md p-2 -m-2 hover:bg-accent"
                          >
                            <span className="flex items-center justify-between gap-2">
                              <span className="font-medium">{displayName(subject)}</span>
                              <TurnStatusBadge status={turn.status} />
                            </span>
                            <span className="flex items-center gap-2 text-sm text-muted-foreground">
                              <ChannelIndicator channel={turn.channel} origin={turn.origin} compact />
                              {formatRelative(turn.created_at, now)}
                            </span>
                          </Link>
                        </li>
                      ))}
                    </ul>
                  )}
                </CardContent>
              </Card>
            </section>
          </div>
        </div>
      )}
    </AppShell>
  );
}
