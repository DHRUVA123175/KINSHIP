"use client";

/**
 * Primary navigation. A sidebar on desktop; on phones a top bar whose menu button opens the same
 * links in a sheet. The current page is marked with aria-current.
 */
import { LayoutDashboard, Menu, Settings, UserPlus } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ComponentType, type ReactNode } from "react";

import { BrandMark } from "@/components/BrandMark";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { cn } from "@/lib/utils";

type NavItem = { href: string; label: string; icon: ComponentType<{ className?: string }>; match: (path: string) => boolean };

const ITEMS: NavItem[] = [
  {
    href: "/dashboard",
    label: "Dashboard",
    icon: LayoutDashboard,
    match: (path) => path === "/dashboard" || (path.startsWith("/subjects/") && path !== "/subjects/new"),
  },
  { href: "/subjects/new", label: "Add a person", icon: UserPlus, match: (path) => path === "/subjects/new" },
  { href: "/settings", label: "Settings", icon: Settings, match: (path) => path.startsWith("/settings") },
];

function NavLinks({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  return (
    <ul className="flex flex-col gap-1">
      {ITEMS.map((item) => {
        const active = item.match(pathname);
        const Icon = item.icon;
        return (
          <li key={item.href}>
            <Link
              href={item.href}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              className={cn(
                "flex min-h-11 items-center gap-3 rounded-md px-3 text-sm font-medium transition-colors",
                "hover:bg-accent hover:text-accent-foreground",
                active ? "bg-secondary text-secondary-foreground" : "text-muted-foreground",
              )}
            >
              <Icon className="size-4 shrink-0" aria-hidden />
              {item.label}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

function Brand() {
  return (
    <Link href="/dashboard" className="flex items-center gap-2 rounded-md font-semibold tracking-tight">
      <BrandMark />
      <span>KINSHIP</span>
    </Link>
  );
}

export function SidebarNav({ footer }: { footer: ReactNode }) {
  return (
    <div className="sticky top-0 flex h-dvh flex-col gap-6 border-r bg-card/50 p-4">
      <Brand />
      <nav aria-label="Primary" className="flex-1">
        <NavLinks />
      </nav>
      {footer}
    </div>
  );
}

export function MobileNav({ footer, actions }: { footer: ReactNode; actions: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="sticky top-0 z-40 flex h-14 items-center justify-between gap-2 border-b bg-background/95 px-3 backdrop-blur supports-[backdrop-filter]:bg-background/80">
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetTrigger asChild>
          <Button variant="ghost" size="icon" aria-label="Open navigation menu">
            <Menu className="size-5" aria-hidden />
          </Button>
        </SheetTrigger>
        <SheetContent side="left" className="w-72 p-4">
          <SheetHeader className="p-0">
            <SheetTitle className="sr-only">Navigation</SheetTitle>
            <SheetDescription className="sr-only">Go to another page</SheetDescription>
            <Brand />
          </SheetHeader>
          <nav aria-label="Primary" className="mt-6 flex-1">
            <NavLinks onNavigate={() => setOpen(false)} />
          </nav>
          {footer}
        </SheetContent>
      </Sheet>
      <Brand />
      <div className="flex items-center gap-1">{actions}</div>
    </div>
  );
}
