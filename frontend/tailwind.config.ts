/**
 * Tailwind 4 theme configuration, loaded from styles/globals.css with `@config`.
 *
 * Every color resolves to a shadcn/ui CSS variable defined in globals.css, so light and dark
 * themes switch by toggling the `dark` class (next-themes) without regenerating utilities.
 * Content sources are detected automatically by Tailwind 4.
 */
import type { Config } from "tailwindcss";

const token = (name: string): string => `var(--${name})`;

const config: Config = {
  content: [],
  theme: {
    extend: {
      colors: {
        background: token("background"),
        foreground: token("foreground"),
        card: { DEFAULT: token("card"), foreground: token("card-foreground") },
        popover: { DEFAULT: token("popover"), foreground: token("popover-foreground") },
        primary: { DEFAULT: token("primary"), foreground: token("primary-foreground") },
        secondary: { DEFAULT: token("secondary"), foreground: token("secondary-foreground") },
        muted: { DEFAULT: token("muted"), foreground: token("muted-foreground") },
        accent: { DEFAULT: token("accent"), foreground: token("accent-foreground") },
        destructive: {
          DEFAULT: token("destructive"),
          foreground: token("destructive-foreground"),
        },
        success: token("success"),
        warning: token("warning"),
        info: token("info"),
        level: {
          emergency: token("level-emergency"),
          urgent: token("level-urgent"),
          routine: token("level-routine"),
          monitor: token("level-monitor"),
        },
        border: token("border"),
        input: token("input"),
        ring: token("ring"),
        chart: {
          1: token("chart-1"),
          2: token("chart-2"),
          3: token("chart-3"),
          4: token("chart-4"),
          5: token("chart-5"),
        },
      },
      borderRadius: {
        sm: "calc(var(--radius) - 4px)",
        md: "calc(var(--radius) - 2px)",
        lg: "var(--radius)",
        xl: "calc(var(--radius) + 4px)",
      },
      fontFamily: {
        sans: [
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "Roboto",
          "Helvetica Neue",
          "Arial",
          "sans-serif",
        ],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      keyframes: {
        "pulse-ring": {
          "0%": { boxShadow: "0 0 0 0 color-mix(in oklch, var(--primary) 45%, transparent)" },
          "100%": { boxShadow: "0 0 0 10px transparent" },
        },
      },
      animation: {
        "pulse-ring": "pulse-ring 1.4s ease-out infinite",
      },
    },
  },
};

export default config;
