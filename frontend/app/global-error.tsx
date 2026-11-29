"use client";

/** Last-resort boundary when the root layout itself fails. Renders its own document. */
import "@/styles/globals.css";

export default function GlobalError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <html lang="en">
      <body className="mx-auto flex min-h-dvh max-w-lg flex-col justify-center gap-4 bg-background p-6 font-sans text-foreground">
        <h1 className="text-2xl font-semibold">KINSHIP could not load</h1>
        <p className="text-muted-foreground">Something failed before the page could start. Your data is safe.</p>
        <button
          type="button"
          onClick={reset}
          className="min-h-11 w-fit rounded-md bg-primary px-4 font-medium text-primary-foreground"
        >
          Try again
        </button>
      </body>
    </html>
  );
}
