"use client";

/**
 * Ask KINSHIP something about this person. Starts a turn and opens the live turn viewer.
 * A per-submission Idempotency-Key makes double taps and retries return the same turn.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Send } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { ApiRequestError, browserApi, type AppId } from "@/lib/api";
import { queryKeys, turnsQuery } from "@/lib/queries";

const MAX_LENGTH = 8000;
const SUGGESTIONS: Record<AppId, string[]> = {
  a_family_caregiver: [
    "She started a new prescription today. What should I ask her doctor?",
    "What changed this week, and does anything need me?",
    "Help me draft an update for my brother.",
  ],
  b_post_discharge: [
    "Prepare today's visit briefing.",
    "She reported a fever again yesterday.",
    "Check how the medicines are going since discharge.",
  ],
};

export function StartTurnForm({ subjectId, appId, name }: { subjectId: string; appId: AppId; name: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const inputId = useId();
  const [text, setText] = useState("");
  const keyRef = useRef<string | null>(null);
  const turns = useQuery(turnsQuery(browserApi, subjectId));
  const active = turns.data?.items.find((turn) => ["queued", "running", "paused"].includes(turn.status));

  const mutation = useMutation({
    mutationFn: (message: string) => {
      keyRef.current ??= crypto.randomUUID();
      return browserApi.startTurn(appId, subjectId, message, keyRef.current);
    },
    onSuccess: async (turn) => {
      keyRef.current = null;
      await queryClient.invalidateQueries({ queryKey: queryKeys.turns(subjectId) });
      router.push(`/subjects/${subjectId}/turns/${turn.turn_id}`);
    },
    onError: async (error) => {
      keyRef.current = null;
      if (error instanceof ApiRequestError && error.code === "turn_in_progress") {
        await queryClient.invalidateQueries({ queryKey: queryKeys.turns(subjectId) });
        toast.warning("A turn is still open for this person. Finish or review it first.");
      } else if (error instanceof ApiRequestError && error.status === 429) {
        toast.error(`Too many requests. Try again in ${error.retryAfterSeconds ?? 30} seconds.`);
      } else {
        toast.error(error instanceof ApiRequestError ? error.message : "Could not start. Try again.");
      }
    },
  });

  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    const message = text.trim();
    if (!message || mutation.isPending) return;
    mutation.mutate(message);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) submit();
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-3">
      <Label htmlFor={inputId} className="text-base font-semibold">
        Ask about {name}
      </Label>
      {active ? (
        <p className="rounded-md border border-warning/40 bg-warning/10 p-3 text-sm" role="status">
          A turn is open.{" "}
          <Link href={`/subjects/${subjectId}/turns/${active.turn_id}`} className="font-medium underline underline-offset-4">
            {active.status === "paused" ? "Review it" : "Watch it"}
          </Link>{" "}
          before starting another.
        </p>
      ) : null}
      <Textarea
        id={inputId}
        value={text}
        onChange={(e) => setText(e.target.value.slice(0, MAX_LENGTH))}
        onKeyDown={onKeyDown}
        rows={3}
        placeholder="What happened, or what do you need?"
        aria-describedby={`${inputId}-hint`}
        className="min-h-24 text-base"
      />
      <div className="flex flex-wrap gap-2" aria-label="Suggestions">
        {SUGGESTIONS[appId].map((suggestion) => (
          <Button key={suggestion} type="button" size="sm" variant="secondary" className="h-auto whitespace-normal py-1.5 text-left" onClick={() => setText(suggestion)}>
            {suggestion}
          </Button>
        ))}
      </div>
      <div className="flex items-center justify-between gap-3">
        <p id={`${inputId}-hint`} className="text-xs text-muted-foreground">
          Answers cite their sources. Messages to others wait for your approval.
        </p>
        <Button type="submit" disabled={!text.trim() || mutation.isPending || Boolean(active)}>
          {mutation.isPending ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <Send className="size-4" aria-hidden />}
          Start
        </Button>
      </div>
    </form>
  );
}
