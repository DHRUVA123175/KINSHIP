"use client";

/**
 * Channel preferences per person: which channels have a phone number on file, and adding one.
 * Numbers are write-only (stored as a keyed hash by the backend), so they are never displayed.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Plus } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { toast } from "sonner";

import { ChannelIndicator } from "@/components/ChannelIndicator";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ApiRequestError, browserApi, CONTACT_CHANNELS, contactInputSchema, type ContactChannel, type SubjectSummary } from "@/lib/api";
import { queryKeys, subjectQuery } from "@/lib/queries";
import { displayName } from "@/lib/subject";

const LABEL: Record<ContactChannel, string> = { sms: "SMS", whatsapp: "WhatsApp", ussd: "USSD" };

function Row({ summary }: { summary: SubjectSummary }) {
  const id = useId();
  const queryClient = useQueryClient();
  const subject = useQuery(subjectQuery(browserApi, summary.subject_id));
  const [channel, setChannel] = useState<ContactChannel>("whatsapp");
  const [address, setAddress] = useState("");
  const [error, setError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: () =>
      browserApi.patchSubject(summary.subject_id, { contacts: [contactInputSchema.parse({ channel, address })] }),
    onSuccess: (saved) => {
      queryClient.setQueryData(queryKeys.subject(saved.subject_id), saved);
      setAddress("");
      toast.success(`${LABEL[channel]} number added`);
    },
    onError: (err) => {
      const message =
        err instanceof ApiRequestError && err.code === "contact_in_use"
          ? "That number is registered to someone else."
          : err instanceof ApiRequestError
            ? err.message
            : "Could not add the number.";
      setError(message);
    },
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const parsed = contactInputSchema.safeParse({ channel, address });
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "Check the number");
      return;
    }
    setError(null);
    mutation.mutate();
  };
  const name = subject.data ? displayName(subject.data) : displayName(summary);
  return (
    <li className="flex flex-col gap-3 py-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{name}</span>
        {subject.data?.contact_channels.length ? (
          subject.data.contact_channels.map((c) => <ChannelIndicator key={c} channel={c} />)
        ) : (
          <span className="text-sm text-muted-foreground">Web only</span>
        )}
      </div>
      <form onSubmit={submit} className="grid gap-2 sm:grid-cols-[9rem_1fr_auto] sm:items-end" noValidate>
        <div className="flex flex-col gap-1">
          <Label htmlFor={`${id}-channel`} className="text-xs text-muted-foreground">
            Channel
          </Label>
          <Select value={channel} onValueChange={(v) => setChannel(v as ContactChannel)}>
            <SelectTrigger id={`${id}-channel`} className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {CONTACT_CHANNELS.map((c) => (
                <SelectItem key={c} value={c}>
                  {LABEL[c]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="flex flex-col gap-1">
          <Label htmlFor={`${id}-address`} className="text-xs text-muted-foreground">
            Phone number
          </Label>
          <Input
            id={`${id}-address`}
            type="tel"
            inputMode="tel"
            autoComplete="off"
            placeholder="+15555550100"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            aria-invalid={Boolean(error)}
            aria-describedby={error ? `${id}-error` : undefined}
          />
        </div>
        <Button type="submit" variant="outline" disabled={mutation.isPending || !address.trim()}>
          {mutation.isPending ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <Plus className="size-4" aria-hidden />}
          Add
        </Button>
        {error ? (
          <p id={`${id}-error`} className="text-sm text-destructive sm:col-span-3">
            {error}
          </p>
        ) : null}
      </form>
    </li>
  );
}

export function ChannelPreferences({ subjects }: { subjects: SubjectSummary[] }) {
  if (subjects.length === 0) return <p className="text-sm text-muted-foreground">Add a person first.</p>;
  return (
    <ul className="divide-y">
      {subjects.map((summary) => (
        <Row key={summary.subject_id} summary={summary} />
      ))}
    </ul>
  );
}
