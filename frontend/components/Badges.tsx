/** Escalation-level and turn-status badges. Text always states the level; color is secondary. */
import { AlertOctagon, CheckCircle2, CircleDashed, Clock, Eye, Loader2, PauseCircle, XCircle } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { EscalationLevel, TurnStatus } from "@/lib/api";
import { LEVEL_LABELS } from "@/lib/subject";
import { cn } from "@/lib/utils";

const LEVEL_STYLE: Record<EscalationLevel, string> = {
  emergency: "border-level-emergency/40 bg-level-emergency/10 text-level-emergency",
  urgent: "border-level-urgent/40 bg-level-urgent/10 text-level-urgent",
  routine: "border-level-routine/40 bg-level-routine/10 text-level-routine",
  monitor: "border-level-monitor/40 bg-level-monitor/10 text-level-monitor",
  none: "border-border bg-muted text-muted-foreground",
};

const LEVEL_ICON = { emergency: AlertOctagon, urgent: Clock, routine: Clock, monitor: Eye, none: CircleDashed };

export function LevelBadge({ level, className }: { level: EscalationLevel; className?: string }) {
  const Icon = LEVEL_ICON[level];
  return (
    <Badge variant="outline" className={cn("gap-1 font-medium", LEVEL_STYLE[level], className)}>
      <Icon className="size-3" aria-hidden />
      {LEVEL_LABELS[level]}
    </Badge>
  );
}

const STATUS: Record<TurnStatus, { label: string; style: string; icon: typeof Loader2; spin?: boolean }> = {
  queued: { label: "Queued", style: "text-muted-foreground", icon: CircleDashed },
  running: { label: "Working", style: "border-primary/40 text-primary", icon: Loader2, spin: true },
  paused: { label: "Needs review", style: "border-warning/50 bg-warning/10 text-warning", icon: PauseCircle },
  completed: { label: "Done", style: "border-success/40 bg-success/10 text-success", icon: CheckCircle2 },
  failed: { label: "Did not finish", style: "border-destructive/40 bg-destructive/10 text-destructive", icon: XCircle },
};

export function TurnStatusBadge({ status, className }: { status: TurnStatus; className?: string }) {
  const meta = STATUS[status];
  const Icon = meta.icon;
  return (
    <Badge variant="outline" className={cn("gap-1 font-medium", meta.style, className)}>
      <Icon className={cn("size-3", meta.spin && "animate-spin")} aria-hidden />
      {meta.label}
    </Badge>
  );
}
