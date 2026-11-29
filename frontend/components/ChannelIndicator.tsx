/** Shows which channel a turn or message arrived on (web, WhatsApp, SMS, USSD) and its origin. */
import { CalendarClock, Globe, Hash, MessageCircle, MessageSquare, Webhook } from "lucide-react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

const CHANNELS = {
  web: { label: "Web", icon: Globe, description: "Sent from the KINSHIP web app" },
  whatsapp: { label: "WhatsApp", icon: MessageCircle, description: "Arrived by WhatsApp" },
  sms: { label: "SMS", icon: MessageSquare, description: "Arrived by text message" },
  ussd: { label: "USSD", icon: Hash, description: "Arrived from a USSD menu on a basic phone" },
} as const;

const ORIGINS = {
  scheduler: { label: "Scheduled", icon: CalendarClock },
  webhook: { label: "Provider", icon: Webhook },
} as const;

export function ChannelIndicator({
  channel,
  origin,
  compact = false,
  className,
}: {
  channel: string;
  origin?: string;
  compact?: boolean;
  className?: string;
}) {
  const meta = channel in CHANNELS ? CHANNELS[channel as keyof typeof CHANNELS] : null;
  const Icon = meta?.icon ?? Globe;
  const label = meta?.label ?? channel;
  const originMeta = origin && origin in ORIGINS ? ORIGINS[origin as keyof typeof ORIGINS] : null;
  const description = `${meta?.description ?? `Channel: ${channel}`}${originMeta ? ` (${originMeta.label.toLowerCase()})` : ""}`;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          className={cn(
            "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs font-medium text-muted-foreground",
            className,
          )}
          tabIndex={0}
        >
          <Icon className="size-3.5" aria-hidden />
          {compact ? <span className="sr-only">{description}</span> : <span>{label}</span>}
          {originMeta && !compact ? (
            <>
              <span aria-hidden>·</span>
              <originMeta.icon className="size-3" aria-hidden />
              <span>{originMeta.label}</span>
            </>
          ) : null}
        </span>
      </TooltipTrigger>
      <TooltipContent>{description}</TooltipContent>
    </Tooltip>
  );
}
