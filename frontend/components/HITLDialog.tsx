"use client";

/**
 * Resolve a human-in-the-loop interrupt. Shows what KINSHIP wants to do, the sources behind it,
 * and exactly the options the interrupt offered. Nothing is sent until a person chooses; there is
 * no default option. The decision is recorded with the signed-in user as `decided_by`.
 */
import { useMutation } from "@tanstack/react-query";
import { Check, Loader2, ShieldQuestion, X } from "lucide-react";
import { useId, useState } from "react";
import { toast } from "sonner";

import { CitationChip } from "@/components/CitationChip";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { ApiRequestError, browserApi } from "@/lib/api";
import { citationCode, splitReferenceCodes } from "@/lib/citations";
import type { HitlLive } from "@/lib/store";
import { humanize } from "@/lib/utils";

const KIND_TITLES: Record<string, string> = {
  PlanApproval: "Approve before it is sent",
  EscalationConfirmation: "Confirm this escalation",
  TeachBackFailure: "Teach-back needs a person",
  VerificationExhausted: "A check could not pass",
};

const OPTION_LABELS: Record<string, string> = { approve: "Approve and send", reject: "Do not send" };

export function HITLDialog({
  open,
  onOpenChange,
  hitl,
  turnId,
  subjectId,
  timeZone,
  onResolved,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  hitl: HitlLive;
  turnId: string;
  subjectId: string;
  timeZone: string;
  onResolved: (option: string) => void;
}) {
  const reasonId = useId();
  const [reason, setReason] = useState("");
  const mutation = useMutation({
    mutationFn: (option: string) =>
      browserApi.resolveHitl(turnId, hitl.decisionId, { option, reason: reason.trim() || undefined }),
    onSuccess: (result) => {
      toast.success(result.option === "approve" ? "Approved. Continuing the turn." : "Recorded. Nothing was sent.");
      onResolved(result.option);
    },
    onError: (error) => {
      if (error instanceof ApiRequestError && error.status === 409) {
        toast.info("This decision was already made. Showing the latest.");
        onResolved("unknown");
        return;
      }
      toast.error(error instanceof ApiRequestError ? error.message : "Could not record the decision. Try again.");
    },
  });

  const ordered = [...hitl.options].sort((a, b) => (a === "approve" ? -1 : b === "approve" ? 1 : 0));

  return (
    <Dialog open={open} onOpenChange={(next) => (!mutation.isPending ? onOpenChange(next) : undefined)}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <ShieldQuestion className="size-5 text-warning" aria-hidden />
            {KIND_TITLES[hitl.kind] ?? humanize(hitl.kind)}
          </DialogTitle>
          <DialogDescription>Nothing goes out until you decide. Your choice is saved in the audit trail.</DialogDescription>
        </DialogHeader>

        <div className="flex flex-col gap-4">
          <div className="rounded-lg border bg-muted/50 p-3">
            <p className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">What would be sent</p>
            <p className="text-sm leading-relaxed whitespace-pre-line">
              {hitl.summary
                ? splitReferenceCodes(hitl.summary).map((part, index) => {
                    if (part.kind === "text") return <span key={index}>{part.text}</span>;
                    const citation = hitl.evidence.find((item) => citationCode(item.ref) === part.code);
                    return citation ? (
                      <CitationChip key={index} subjectId={subjectId} citation={citation} timeZone={timeZone} className="mx-0.5" />
                    ) : (
                      <span key={index} className="font-mono text-xs">[{part.code}]</span>
                    );
                  })
                : "No summary was provided."}
            </p>
          </div>
          {hitl.evidence.length > 0 ? (
            <div>
              <p className="mb-1.5 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                Sources ({hitl.evidence.length})
              </p>
              <div className="flex flex-wrap gap-1.5">
                {hitl.evidence.map((citation, index) => (
                  <CitationChip key={`${citation.ref}-${index}`} subjectId={subjectId} citation={citation} timeZone={timeZone} />
                ))}
              </div>
            </div>
          ) : null}
          <div className="flex flex-col gap-2">
            <Label htmlFor={reasonId}>Note for the record (optional)</Label>
            <Textarea
              id={reasonId}
              value={reason}
              onChange={(e) => setReason(e.target.value.slice(0, 500))}
              rows={2}
              placeholder="Why you chose this"
            />
          </div>
        </div>

        <DialogFooter className="gap-2 sm:gap-2">
          {ordered.map((option) => (
            <Button
              key={option}
              variant={option === "approve" ? "default" : option === "reject" ? "outline" : "secondary"}
              size="lg"
              disabled={mutation.isPending}
              onClick={() => mutation.mutate(option)}
            >
              {mutation.isPending && mutation.variables === option ? (
                <Loader2 className="size-4 animate-spin" aria-hidden />
              ) : option === "approve" ? (
                <Check className="size-4" aria-hidden />
              ) : option === "reject" ? (
                <X className="size-4" aria-hidden />
              ) : null}
              {OPTION_LABELS[option] ?? humanize(option)}
            </Button>
          ))}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
