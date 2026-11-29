"use client";

/** Registers public/sw.js (offline shell) in production builds only. */
import { useEffect } from "react";

export function ServiceWorkerRegistration() {
  useEffect(() => {
    if (process.env.NODE_ENV !== "production" || !("serviceWorker" in navigator)) return;
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch((error: unknown) => {
      console.warn("service_worker_registration_failed", error instanceof Error ? error.name : "unknown");
    });
  }, []);
  return null;
}
