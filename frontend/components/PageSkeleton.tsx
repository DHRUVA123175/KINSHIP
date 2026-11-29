/**
 * Skeleton screen used by route loading states while server data streams in. It reserves the
 * same sidebar and header geometry as AppShell so content does not jump when it arrives.
 */
import { Skeleton } from "@/components/ui/skeleton";

export function PageSkeleton({ cards = 4 }: { cards?: number }) {
  return (
    <div className="min-h-dvh md:grid md:grid-cols-[15rem_minmax(0,1fr)]">
      <div aria-hidden className="hidden h-dvh border-r bg-card/50 p-4 md:flex md:flex-col md:gap-6">
        <Skeleton className="h-7 w-28" />
        <div className="flex flex-col gap-2">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      </div>
      <div className="min-w-0">
        <div aria-hidden className="flex h-14 items-center border-b px-3 md:hidden">
          <Skeleton className="h-7 w-28" />
        </div>
        <div className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-6 lg:px-8 lg:py-8" aria-busy="true" role="status">
          <span className="sr-only">Loading</span>
          <Skeleton className="mb-2 h-4 w-40" />
          <Skeleton className="mb-8 h-9 w-64" />
          <div className="grid gap-4 sm:grid-cols-2">
            {Array.from({ length: cards }, (_, index) => (
              <Skeleton key={index} className="h-32 w-full" />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
