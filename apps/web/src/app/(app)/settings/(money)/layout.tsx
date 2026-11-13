"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { canSee, MONEY_TABS } from "@/lib/nav";
import { useMe } from "@/lib/session";
import { cn } from "@/lib/utils";

/** Settings → Currencies & Periods: currencies and rates, the salary cycle and accounting periods, as tabs. The URLs
 * stay /settings/currencies, /settings/salary-cycle and /settings/periods ((money) is a route group). */
export default function MoneySettingsLayout({ children }: { children: ReactNode }) {
  const me = useMe();
  const pathname = usePathname();
  const isAdmin = me.roles.some((r) => r.key === "admin");
  const tabs = MONEY_TABS.filter((t) => canSee(t, me.permissions, me.restricted_access, isAdmin));
  return (
    <>
      {tabs.length > 1 && (
        <nav aria-label="Currencies and periods" className="mb-5 flex gap-1 overflow-x-auto border-b">
          {tabs.map((t) => {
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
