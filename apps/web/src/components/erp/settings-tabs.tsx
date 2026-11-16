"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { canSee, type NavItem } from "@/lib/nav";
import { useMe } from "@/lib/session";
import { cn } from "@/lib/utils";

/** Several settings pages under one menu entry, as tabs (lib/nav.ts: an item's `tabs`). Each tab shows to those who
 * may open it; with only one, no tab bar. */
export function SettingsTabs({ tabs, label, children }: { tabs: NavItem[]; label: string; children: ReactNode }) {
  const me = useMe();
  const pathname = usePathname();
  const isAdmin = me.roles.some((r) => r.key === "admin");
  const shown = tabs.filter((t) => canSee(t, me.permissions, me.restricted_access, isAdmin));
  return (
    <>
      {shown.length > 1 && (
        <nav aria-label={label} className="mb-5 flex gap-1 overflow-x-auto border-b">
          {shown.map((t) => {
            const active = pathname === t.href;
            return (
              <Link
                key={t.href}
                href={t.href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "-mb-px flex shrink-0 items-center gap-2 border-b-2 px-3 py-2 text-sm font-medium transition-colors",
                  active ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
                )}
              >
                <t.icon className="size-4" aria-hidden />
                {t.label}
              </Link>
            );
          })}
        </nav>
      )}
      {children}
    </>
  );
}
