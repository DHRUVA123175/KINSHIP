/**
 * Authenticated page frame (Server Component): sidebar or mobile bar, user menu, skip link, and
 * the <main> landmark. Sign-out is a server action.
 */
import { LogOut } from "lucide-react";
import Image from "next/image";
import type { ReactNode } from "react";

import { MobileNav, SidebarNav } from "@/components/nav";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Button } from "@/components/ui/button";
import { signOut, type AppUser } from "@/lib/auth";

function UserBlock({ user }: { user: AppUser }) {
  const label = user.name ?? user.login ?? "Signed in";
  return (
    <div className="flex items-center gap-3 border-t pt-4">
      {user.image ? (
        <Image src={user.image} alt="" width={32} height={32} className="size-8 rounded-full" />
      ) : (
        <span aria-hidden className="flex size-8 items-center justify-center rounded-full bg-secondary text-sm font-medium">
          {label.charAt(0).toUpperCase()}
        </span>
      )}
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium">{label}</p>
        {user.login ? <p className="truncate text-xs text-muted-foreground">@{user.login}</p> : null}
      </div>
      <form
        action={async () => {
          "use server";
          await signOut({ redirectTo: "/login" });
        }}
      >
        <Button type="submit" variant="ghost" size="icon" aria-label="Sign out">
          <LogOut className="size-4" aria-hidden />
        </Button>
      </form>
    </div>
  );
}

export function AppShell({ user, children }: { user: AppUser; children: ReactNode }) {
  const footer = (
    <div className="flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <span className="text-xs text-muted-foreground">Appearance</span>
        <ThemeToggle />
      </div>
      <UserBlock user={user} />
    </div>
  );
  return (
    <div className="min-h-dvh md:grid md:grid-cols-[15rem_minmax(0,1fr)]">
      <a
        href="#main"
        className="sr-only z-50 rounded-md bg-primary px-4 py-2 text-primary-foreground focus:not-sr-only focus:fixed focus:left-4 focus:top-4"
      >
        Skip to main content
      </a>
      <aside className="hidden md:block">
        <SidebarNav footer={footer} />
      </aside>
      <div className="min-w-0">
        <div className="md:hidden">
          <MobileNav footer={<div className="mt-auto pt-6">{footer}</div>} actions={<ThemeToggle />} />
        </div>
        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-6xl px-4 py-6 outline-none sm:px-6 lg:px-8 lg:py-8">
          {children}
        </main>
      </div>
    </div>
  );
}
