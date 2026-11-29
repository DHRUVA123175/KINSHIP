/** Add a person. The form itself is the only client island. */
import type { Metadata } from "next";

import { AppShell } from "@/components/AppShell";
import { PageHeader } from "@/components/PageHeader";
import { SubjectForm } from "@/components/SubjectForm";
import { Card, CardContent } from "@/components/ui/card";
import { requireUser } from "@/lib/auth";

export const metadata: Metadata = { title: "Add a person", robots: { index: false } };

export default async function NewSubjectPage() {
  const user = await requireUser();
  return (
    <AppShell user={user}>
      <PageHeader
        title="Add a person"
        description="Start with what you know. You can add medications and numbers now or later."
      />
      <Card className="max-w-3xl">
        <CardContent>
          <SubjectForm />
        </CardContent>
      </Card>
    </AppShell>
  );
}
