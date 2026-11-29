/**
 * Readable summaries of worker outputs that people act on: the teach-back lesson (App B
 * educator) and the CHW briefing. Other workers' outputs stay in their cited claims.
 * Values come from the audited worker result; nothing is generated here.
 */
import { BookOpenCheck, ClipboardList } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { humanize } from "@/lib/utils";

const OUTCOME_TEXT: Record<string, string> = {
  asked: "Question sent, waiting for a reply",
  in_progress: "Re-taught, waiting for a reply",
  passed: "Understood",
  escalated: "Needs the health worker in person",
  insufficient_data: "No lesson prepared",
};

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
}

function TeachBack({ output }: { output: Record<string, unknown> }) {
  const explanation = typeof output.explanation === "string" ? output.explanation : "";
  const question = typeof output.teach_back_question === "string" ? output.teach_back_question : "";
  const outcome = typeof output.outcome === "string" ? output.outcome : "asked";
  const score = typeof output.comprehension_score === "number" ? output.comprehension_score : 0;
  const level = typeof output.literacy_level === "string" ? output.literacy_level : "";
  const attempts = typeof output.attempts_count === "number" ? output.attempts_count : 0;
  return (
    <section aria-label="Teach-back" className="flex flex-col gap-3 rounded-lg border border-primary/30 bg-primary/5 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="flex items-center gap-1.5 text-sm font-semibold">
          <BookOpenCheck className="size-4 text-primary" aria-hidden /> Teach-back
        </h4>
        <Badge variant="outline">{OUTCOME_TEXT[outcome] ?? humanize(outcome)}</Badge>
        {level ? <Badge variant="secondary">Reading level {level}</Badge> : null}
        <span className="text-xs text-muted-foreground">
          {attempts} {attempts === 1 ? "reply" : "replies"} scored · best {Math.round(score * 100)}%
        </span>
      </div>
      {explanation ? (
        <div>
          <p className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">Lesson</p>
          <p className="text-sm whitespace-pre-line">{explanation}</p>
        </div>
      ) : null}
      {question ? (
        <div>
          <p className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">Question</p>
          <p className="text-sm font-medium">{question}</p>
        </div>
      ) : null}
    </section>
  );
}

function Briefing({ output }: { output: Record<string, unknown> }) {
  const concerns = strings(output.prioritized_concerns);
  const questions = strings(output.suggested_questions);
  return (
    <section aria-label="CHW briefing" className="flex flex-col gap-3 rounded-lg border p-3">
      <h4 className="flex items-center gap-1.5 text-sm font-semibold">
        <ClipboardList className="size-4 text-primary" aria-hidden /> CHW briefing
      </h4>
      {concerns.length ? (
        <ol className="flex list-decimal flex-col gap-1 pl-5 text-sm">
          {concerns.map((concern) => (
            <li key={concern}>{concern}</li>
          ))}
        </ol>
      ) : null}
      {questions.length ? (
        <div>
          <p className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">Ask about</p>
          <ul className="flex list-disc flex-col gap-1 pl-5 text-sm">
            {questions.map((question) => (
              <li key={question}>{question}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

export function WorkerOutputSummary({ worker, output }: { worker: string; output: Record<string, unknown> | null }) {
  if (!output) return null;
  if (worker === "health_educator") return <TeachBack output={output} />;
  if (worker === "chw_briefing") return <Briefing output={output} />;
  return null;
}
