/**
 * The verifier's checks for one worker: one row per attempt with its verdict and defect codes.
 * A failed attempt is retried with the defects fed back to the worker, so "passed after one
 * retry" is a normal, visible outcome.
 */
import { CheckCircle2, Loader2, RotateCcw, ShieldAlert, ShieldCheck } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { AttemptLive } from "@/lib/store";
import { cn, humanize } from "@/lib/utils";

const VERDICT = {
  pass: { label: "Passed", style: "border-success/40 bg-success/10 text-success" },
  fail: { label: "Sent back", style: "border-warning/50 bg-warning/10 text-warning" },
  escalate: { label: "Escalated", style: "border-destructive/40 bg-destructive/10 text-destructive" },
} as const;

export function VerifierCard({ attempts }: { attempts: AttemptLive[] }) {
  const checked = attempts.filter((attempt) => attempt.verification);
  const verifier = checked[0]?.verification?.verifier;
  const retries = Math.max(0, attempts.length - 1);
  const final = checked.at(-1)?.verification?.verdict;
  const pending = attempts.some((attempt) => !attempt.verification);
  return (
    <section
      aria-label="Verification"
      className={cn(
        "rounded-lg border p-3 transition-colors",
        final === "pass" ? "border-success/30 bg-success/5" : final ? "border-warning/40 bg-warning/5" : "border-dashed",
      )}
    >
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h4 className="flex items-center gap-1.5 text-sm font-medium">
          {final === "pass" ? (
            <ShieldCheck className="size-4 text-success" aria-hidden />
          ) : final ? (
            <ShieldAlert className="size-4 text-warning" aria-hidden />
          ) : (
            <Loader2 className="size-4 animate-spin text-muted-foreground" aria-hidden />
          )}
          {verifier ? humanize(verifier) : "Verifier"}
        </h4>
        {retries > 0 ? (
          <span className="flex items-center gap-1 text-xs text-muted-foreground">
            <RotateCcw className="size-3" aria-hidden />
            {retries} {retries === 1 ? "retry" : "retries"}
          </span>
        ) : null}
      </div>
      <ol className="flex flex-col gap-1.5">
        {attempts.map((attempt) => {
          const verdict = attempt.verification?.verdict;
          const meta = verdict && verdict in VERDICT ? VERDICT[verdict as keyof typeof VERDICT] : null;
          return (
            <li key={attempt.attempt} className="flex flex-wrap items-center gap-2 text-sm">
              <span className="w-20 text-xs text-muted-foreground">Attempt {attempt.attempt}</span>
              {attempt.verification ? (
                <Badge variant="outline" className={cn("gap-1", meta?.style)}>
                  {verdict === "pass" ? <CheckCircle2 className="size-3" aria-hidden /> : null}
                  {meta?.label ?? humanize(verdict ?? "")}
                </Badge>
              ) : (
                <span className="text-xs text-muted-foreground">{pending ? "Checking" : "Not checked"}</span>
              )}
              {attempt.verification?.defectCodes.map((code) => (
                <Badge key={code} variant="secondary" className="font-mono text-[0.7rem]">
                  {code}
                </Badge>
              ))}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
