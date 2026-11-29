/** Dashboard preview of one person: app, open items, latest turn, and contact channels. */
import { ChevronRight, Flag } from "lucide-react";
import Link from "next/link";

import { TurnStatusBadge } from "@/components/Badges";
import { ChannelIndicator } from "@/components/ChannelIndicator";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Subject, SubjectSummary, Turn } from "@/lib/api";
import { appLabel, displayName, profileString } from "@/lib/subject";
import { formatRelative } from "@/lib/utils";

export function SubjectCard({
  summary,
  subject,
  latestTurn,
  now,
}: {
  summary: SubjectSummary;
  subject: Subject | null;
  latestTurn: Turn | null;
  now: number;
}) {
  const name = displayName(subject ?? summary);
  const relationship = subject ? profileString(subject.profile, "relationship") : null;
  const flags = subject?.open_flags.length ?? summary.open_flag_count;
  return (
    <Card className="relative gap-3 transition-shadow focus-within:ring-2 focus-within:ring-ring hover:shadow-md">
      <CardHeader className="gap-1">
        <div className="flex items-start justify-between gap-2">
          <CardTitle className="text-base">
            <h3>
              <Link
                href={`/subjects/${summary.subject_id}`}
                className="after:absolute after:inset-0 after:content-[''] focus-visible:outline-none"
              >
                {name}
              </Link>
            </h3>
          </CardTitle>
          <ChevronRight className="size-4 text-muted-foreground" aria-hidden />
        </div>
        <p className="text-sm text-muted-foreground">
          {relationship ? `${relationship} · ` : null}
          {appLabel(summary.app_id)}
        </p>
      </CardHeader>
      <CardContent className="flex flex-wrap items-center gap-2 text-sm">
        {flags > 0 ? (
          <Badge variant="outline" className="gap-1">
            <Flag className="size-3" aria-hidden />
            {flags} open {flags === 1 ? "item" : "items"}
          </Badge>
        ) : (
          <Badge variant="secondary">No open items</Badge>
        )}
        {latestTurn ? (
          <span className="flex items-center gap-2 text-muted-foreground">
            <TurnStatusBadge status={latestTurn.status} />
            <span>{formatRelative(latestTurn.created_at, now)}</span>
          </span>
        ) : (
          <span className="text-muted-foreground">No turns yet</span>
        )}
        {subject?.contact_channels.map((channel) => (
          <ChannelIndicator key={channel} channel={channel} compact className="relative z-10" />
        ))}
      </CardContent>
    </Card>
  );
}
