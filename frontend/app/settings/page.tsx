/**
 * Settings: account and API identity, appearance, channel preferences per person, and how
 * integrations and keys are handled (server-side only).
 */
import { dehydrate, HydrationBoundary } from "@tanstack/react-query";
import { KeyRound, MessageSquare, Palette, UserRound } from "lucide-react";
import type { Metadata } from "next";
import Image from "next/image";

import { AppShell } from "@/components/AppShell";
import { ChannelPreferences } from "@/components/ChannelPreferences";
import { PageHeader } from "@/components/PageHeader";
import { ThemeSettings } from "@/components/ThemeSettings";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { API_TOKEN_TTL_SECONDS } from "@/lib/api-token";
import { healthQuery, meQuery, subjectQuery, subjectsQuery } from "@/lib/queries";
import { getServerContext } from "@/lib/server-api";
import { humanize } from "@/lib/utils";

export const metadata: Metadata = { title: "Settings", robots: { index: false } };

function SectionCard({ id, icon: Icon, title, description, children }: {
  id: string;
  icon: typeof UserRound;
  title: string;
  description: string;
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
          <CardDescription>{description}</CardDescription>
        </CardHeader>
        <CardContent>{children}</CardContent>
      </Card>
    </section>
  );
}

export default async function SettingsPage() {
  const { user, api, queryClient } = await getServerContext();
  const [me, health, subjects] = await Promise.allSettled([
    queryClient.fetchQuery(meQuery(api)),
    queryClient.fetchQuery(healthQuery(api)),
    queryClient.fetchQuery(subjectsQuery(api)),
  ]);
  const summaries = subjects.status === "fulfilled" ? subjects.value.items.slice(0, 50) : [];
  await Promise.allSettled(summaries.map((s) => queryClient.prefetchQuery(subjectQuery(api, s.subject_id))));

  return (
    <AppShell user={user}>
      <PageHeader title="Settings" description="Your account, how KINSHIP looks, and how each person can reach you." />
      <div className="flex max-w-3xl flex-col gap-6">
        <SectionCard id="account" icon={UserRound} title="Account" description="Signed in with GitHub.">
          <div className="flex items-center gap-4">
            {user.image ? <Image src={user.image} alt="" width={48} height={48} className="size-12 rounded-full" /> : null}
            <div className="min-w-0">
              <p className="font-medium">{user.name ?? user.login}</p>
              {user.login ? <p className="text-sm text-muted-foreground">@{user.login}</p> : null}
              <div className="mt-2 flex flex-wrap gap-1">
                {user.roles.map((role) => (
                  <Badge key={role} variant="secondary">
                    {humanize(role)}
                  </Badge>
                ))}
              </div>
            </div>
          </div>
          {me.status === "fulfilled" ? (
            <dl className="mt-4 grid grid-cols-[8rem_1fr] gap-y-1 text-sm">
              <dt className="text-muted-foreground">API identity</dt>
              <dd className="font-mono break-all">{me.value.sub}</dd>
              <dt className="text-muted-foreground">API roles</dt>
              <dd>{me.value.roles.map(humanize).join(", ")}</dd>
            </dl>
          ) : null}
        </SectionCard>

        <SectionCard id="appearance" icon={Palette} title="Appearance" description="Saved on this device.">
          <ThemeSettings />
        </SectionCard>

        <SectionCard
          id="channels"
          icon={MessageSquare}
          title="Channel preferences"
          description="Add a phone number so a person's SMS, WhatsApp, or USSD messages reach the right record."
        >
          <HydrationBoundary state={dehydrate(queryClient)}>
            <ChannelPreferences subjects={summaries} />
          </HydrationBoundary>
        </SectionCard>

        <SectionCard
          id="keys"
          icon={KeyRound}
          title="Integrations and API keys"
          description="Keys for model providers, Twilio, and Africa's Talking live on the server, never in the browser."
        >
          <dl className="grid grid-cols-[8rem_1fr] gap-y-2 text-sm">
            <dt className="text-muted-foreground">Care service</dt>
            <dd>
              {health.status === "fulfilled" ? (
                <Badge variant="outline" className="border-success/40 bg-success/10 text-success">
                  Connected ({health.value.env})
                </Badge>
              ) : (
                <Badge variant="outline" className="border-destructive/40 text-destructive">
                  Not reachable
                </Badge>
              )}
            </dd>
            <dt className="text-muted-foreground">Browser access</dt>
            <dd>
              Through this site only. Each request carries a {Math.round(API_TOKEN_TTL_SECONDS / 60)}-minute token signed
              on the server.
            </dd>
            <dt className="text-muted-foreground">Personal keys</dt>
            <dd className="text-muted-foreground">
              Not used. Administrators configure provider keys in the server environment.
            </dd>
          </dl>
        </SectionCard>
      </div>
    </AppShell>
  );
}
