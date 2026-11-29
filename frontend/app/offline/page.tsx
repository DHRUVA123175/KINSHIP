/** Static offline page served by the service worker when the network is unreachable. */
import { WifiOff } from "lucide-react";
import type { Metadata } from "next";

import { BrandMark } from "@/components/BrandMark";

export const metadata: Metadata = { title: "Offline", robots: { index: false } };
export const dynamic = "force-static";

export default function OfflinePage() {
  return (
    <main id="main" className="grid min-h-dvh place-items-center px-6 text-center">
      <div className="flex max-w-sm flex-col items-center gap-4">
        <BrandMark className="size-10" />
        <WifiOff className="size-6 text-muted-foreground" aria-hidden />
        <h1 className="text-xl font-semibold">You are offline</h1>
        <p className="text-muted-foreground">
          Care records are never stored on this device, so they need a connection. Reconnect and this page will
          reload.
        </p>
        <a href="/dashboard" className="text-sm font-medium text-primary underline underline-offset-4">
          Try again
        </a>
      </div>
    </main>
  );
}
