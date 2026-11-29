"use client";

/** Section tabs for one person: overview, reflections, audit trail. Links, not ARIA tabs. */
import Link from "next/link";
import { usePathname } from "next/navigation";

import { cn } from "@/lib/utils";

export function SubjectNav({ subjectId }: { subjectId: string }) {
  const pathname = usePathname();
  const base = `/subjects/${subjectId}`;
  const items = [
    { href: base, label: "Overview", active: pathname === base || pathname.startsWith(`${base}/turns`) },
    { href: `${base}/reflections`, label: "Reflections", active: pathname.startsWith(`${base}/reflections`) },
    { href: `${base}/audit`, label: "Audit trail", active: pathname.startsWith(`${base}/audit`) },
  ];
  return (
    <nav aria-label="Person sections" className="-mx-1 mb-6 overflow-x-auto">
      <ul className="flex min-w-max gap-1 border-b px-1">
        {items.map((item) => (
          <li key={item.href}>
            <Link
              href={item.href}
              aria-current={item.active ? "page" : undefined}
              className={cn(
                "inline-flex min-h-11 items-center border-b-2 px-3 text-sm font-medium transition-colors",
                item.active
                  ? "border-primary text-foreground"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {item.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
