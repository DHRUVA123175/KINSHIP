"use client";

/**
 * App B: add a discharge note by pasting it or choosing a text file. The note starts a turn that
 * parses it, prepares a teach-back lesson from it, and briefs the CHW; the live viewer opens.
 *
 * Only plain-text files are read here, in the browser; nothing is uploaded until "Add note".
 * Photos of paper notes need OCR on the server and are not accepted from this form yet.
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileText, Loader2, Upload } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { ApiRequestError, browserApi } from "@/lib/api";
import { queryKeys } from "@/lib/queries";

const MAX_CHARS = 8000;
const MAX_FILE_BYTES = 64 * 1024;

export function DischargeNoteForm({ subjectId, name }: { subjectId: string; name: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const id = useId();
  const fileInput = useRef<HTMLInputElement>(null);
  const keyRef = useRef<string | null>(null);
  const [text, setText] = useState("");
  const [fileName, setFileName] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: (note: string) => {
      keyRef.current ??= crypto.randomUUID();
      return browserApi.startTurn("b_post_discharge", subjectId, note, keyRef.current, "discharge_note");
    },
    onSuccess: async (turn) => {
      keyRef.current = null;
      await queryClient.invalidateQueries({ queryKey: queryKeys.turns(subjectId) });
      router.push(`/subjects/${subjectId}/turns/${turn.turn_id}`);
    },
    onError: (error) => {
      keyRef.current = null;
      if (error instanceof ApiRequestError && error.code === "turn_in_progress") {
        toast.warning("A turn is still open for this person. Finish or review it first.");
      } else {
        toast.error(error instanceof ApiRequestError ? error.message : "Could not add the note. Try again.");
      }
    },
  });

  const onFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (!(file.type.startsWith("text/") || file.name.toLowerCase().endsWith(".txt"))) {
      toast.error("Choose a plain-text file (.txt). Photos of paper notes are not supported here yet.");
      return;
    }
    if (file.size > MAX_FILE_BYTES) {
      toast.error("That file is too large. Paste the relevant part instead.");
      return;
    }
    setText((await file.text()).slice(0, MAX_CHARS));
    setFileName(file.name);
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const note = text.trim();
    if (note && !mutation.isPending) mutation.mutate(note);
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-3" aria-label={`Discharge note for ${name}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Label htmlFor={`${id}-note`} className="flex items-center gap-2 text-base font-semibold">
          <FileText className="size-4 text-primary" aria-hidden /> Discharge note
        </Label>
        <Button type="button" variant="outline" size="sm" onClick={() => fileInput.current?.click()}>
          <Upload className="size-4" aria-hidden /> Choose a text file
        </Button>
        <input
          ref={fileInput}
          type="file"
          accept=".txt,text/plain"
          className="sr-only"
          aria-label="Discharge note file"
          onChange={(e) => void onFile(e)}
        />
      </div>
      <Textarea
        id={`${id}-note`}
        value={text}
        onChange={(e) => {
          setText(e.target.value.slice(0, MAX_CHARS));
          setFileName(null);
        }}
        rows={6}
        placeholder={"Paste the note as written, for example:\nMedicine name 1 tablet every morning\nFollow up at the clinic in 7 days"}
        aria-describedby={`${id}-hint`}
        className="font-mono text-sm"
      />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p id={`${id}-hint`} className="text-xs text-muted-foreground">
          {fileName ? `From ${fileName}. ` : null}KINSHIP reads the note as written and teaches from it. Danger signs
          listed on the note are taught, not treated as a report.
        </p>
        <Button type="submit" disabled={!text.trim() || mutation.isPending}>
          {mutation.isPending ? <Loader2 className="size-4 animate-spin" aria-hidden /> : null}
          Add note
        </Button>
      </div>
    </form>
  );
}
