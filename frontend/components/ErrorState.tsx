/** Friendly error panel with an optional retry action and the request id for support. */
import { AlertTriangle } from "lucide-react";
import type { ReactNode } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

export function ErrorState({
  title = "Something went wrong",
  message,
  requestId,
  action,
}: {
  title?: string;
  message: string;
  requestId?: string | null;
  action?: ReactNode;
}) {
  return (
    <Alert variant="destructive" role="alert">
      <AlertTriangle className="size-4" aria-hidden />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription className="flex flex-col gap-3">
        <p>{message}</p>
        {requestId ? <p className="font-mono text-xs opacity-80">Reference: {requestId}</p> : null}
        {action ? <div>{action}</div> : null}
      </AlertDescription>
    </Alert>
  );
}
