"use client";

/** Route error boundary: a plain explanation and a retry. Error details stay in server logs. */
import Link from "next/link";
import { useEffect } from "react";

import { ErrorState } from "@/components/ErrorState";
import { Button } from "@/components/ui/button";

export default function RouteError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    console.error("route_error", error.digest ?? error.name);
  }, [error]);
  return (
    <main id="main" className="mx-auto flex min-h-[60dvh] max-w-lg flex-col justify-center gap-4 p-6">
      <ErrorState
        title="This page could not load"
        message="The care service did not answer as expected. Your data is safe. Try again in a moment."
        requestId={error.digest}
        action={
          <div className="flex flex-wrap gap-2">
            <Button onClick={reset}>Try again</Button>
            <Button variant="outline" asChild>
              <Link href="/dashboard">Go to dashboard</Link>
            </Button>
          </div>
        }
      />
    </main>
  );
}
