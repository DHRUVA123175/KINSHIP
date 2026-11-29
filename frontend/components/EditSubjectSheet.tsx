"use client";

/** Edit a person in a side sheet; reuses SubjectForm in edit mode. */
import { Pencil } from "lucide-react";
import { useState } from "react";

import { SubjectForm } from "@/components/SubjectForm";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import type { Subject } from "@/lib/api";

export function EditSubjectSheet({ subject }: { subject: Subject }) {
  const [open, setOpen] = useState(false);
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button variant="outline">
          <Pencil className="size-4" aria-hidden /> Edit
        </Button>
      </SheetTrigger>
      <SheetContent className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>Edit details</SheetTitle>
          <SheetDescription>Changes are recorded in the audit trail.</SheetDescription>
        </SheetHeader>
        <div className="px-4 pb-6">
          <SubjectForm subject={subject} onSaved={() => setOpen(false)} />
        </div>
      </SheetContent>
    </Sheet>
  );
}
