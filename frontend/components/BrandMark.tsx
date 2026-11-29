/** The KINSHIP mark (two linked rings) and wordmark. Decorative; the link carries the name. */
import { cn } from "@/lib/utils";

export function BrandMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={cn("size-7", className)} aria-hidden focusable="false">
      <rect width="32" height="32" rx="7" className="fill-primary" />
      <circle cx="12.5" cy="16" r="6" fill="none" strokeWidth="2.4" className="stroke-primary-foreground" />
      <circle cx="19.5" cy="16" r="6" fill="none" strokeWidth="2.4" className="stroke-primary-foreground" />
    </svg>
  );
}
