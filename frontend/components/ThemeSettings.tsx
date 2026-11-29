"use client";

/** Appearance preference as a radio group (light, dark, follow the device). */
import { Monitor, Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import { useSyncExternalStore } from "react";

import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { cn } from "@/lib/utils";

const subscribeNever = () => () => undefined;

const OPTIONS = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "Match device", icon: Monitor },
] as const;

export function ThemeSettings() {
  const { theme, setTheme } = useTheme();
  // The stored theme is only known in the browser; render the neutral choice during SSR.
  const mounted = useSyncExternalStore(subscribeNever, () => true, () => false);
  const value = mounted ? (theme ?? "system") : "system";
  return (
    <RadioGroup value={value} onValueChange={setTheme} aria-label="Color theme" className="grid gap-3 sm:grid-cols-3">
      {OPTIONS.map(({ value: option, label, icon: Icon }) => (
        <Label
          key={option}
          htmlFor={`theme-${option}`}
          className={cn(
            "flex min-h-11 cursor-pointer items-center gap-3 rounded-lg border p-3 font-normal",
            value === option && "border-primary bg-secondary/60",
          )}
        >
          <RadioGroupItem id={`theme-${option}`} value={option} />
          <Icon className="size-4" aria-hidden />
          {label}
        </Label>
      ))}
    </RadioGroup>
  );
}
