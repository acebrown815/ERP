"use client";

import { useQuery } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { api } from "@/lib/api";
import type { EmployeeAccess, GrantLine } from "@/lib/types";

export const SCOPE_TEXT: Record<string, string> = {
  own: "Own records",
  project: "Their projects",
  department: "Their departments",
  all: "Everything",
};

/** Permissions by group, with their scope. */
export function GrantList({ grants }: { grants: GrantLine[] }) {
  const groups = new Map<string, GrantLine[]>();
  for (const g of grants) groups.set(g.group || "Other", [...(groups.get(g.group || "Other") ?? []), g]);
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {[...groups].map(([group, rows]) => (
        <div key={group}>
          <p className="mb-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">{group}</p>
          <ul className="flex flex-col gap-0.5 text-sm">
            {rows.map((g) => (
              <li key={g.key} className="flex justify-between gap-3">
                <span>{g.label}</span>
                <span className="shrink-0 text-muted-foreground">{SCOPE_TEXT[g.scope] ?? g.scope}</span>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

const WEEKLY: Record<string, string> = { role: "as their role says", required: "required on their record", exempt: "not required on their record" };

/** Where one person's access comes from (administrators): roles, restricted access, managing departments, and the
 * weekly report setting, then what it all adds up to. */
export function AccessCard({ employeeId }: { employeeId: string }) {
  const q = useQuery({ queryKey: ["employee-access", employeeId], queryFn: () => api.get<EmployeeAccess>(`/employees/${employeeId}/access`) });
  const [open, setOpen] = useState(false);
  const a = q.data;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2"><ShieldCheck className="size-4" aria-hidden /> Access</CardTitle>
        <CardDescription>Where what they can do comes from. Roles are set in Settings → Users; the rest comes from this record.</CardDescription>
      </CardHeader>
      <CardContent>
        {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !a ? <TableSkeleton rows={3} /> : (
          <>
            <ul className="flex flex-col gap-1.5 text-sm">
              {!a.signed_in && <li>No sign-in linked: they can&apos;t open the ERP.</li>}
              {a.left && <li><Badge variant="muted">Left</Badge> No access: they have left.</li>}
              {a.signed_in && !a.left && (
                <>
                  <li>
                    <span className="text-muted-foreground">Roles: </span>
                    {a.restricted ? <span className="line-through">{a.roles.join(", ") || "none"}</span> : a.roles.join(", ") || "none"}
                    {a.administrator && !a.restricted && <Badge variant="muted" className="ml-2">Everything</Badge>}
                  </li>
                  {a.restricted && (
                    <li><Badge variant="warning">Restricted access</Badge> instead of their roles: {a.restricted}. <Link href="/settings/roles" className="text-primary hover:underline">What it allows</Link></li>
                  )}
                  {a.manages.length > 0 && (
                    <li><Badge variant="success">Department manager</Badge> plus their group: {a.manages.join(", ")}. <Link href="/settings/roles" className="text-primary hover:underline">What it adds</Link></li>
                  )}
                  <li>
                    <span className="text-muted-foreground">Weekly reports: </span>
                    {a.writes_weekly_reports ? "writes them" : "doesn't write them"} ({WEEKLY[a.weekly_report] ?? a.weekly_report})
                  </li>
                </>
              )}
            </ul>
            {a.grants.length > 0 && (
              <div className="mt-4">
                <button type="button" className="text-sm text-primary hover:underline" onClick={() => setOpen(!open)}>
                  {open ? "Hide" : "Show"} everything they can do ({a.grants.length})
                </button>
                {open && <div className="mt-3"><GrantList grants={a.grants} /></div>}
              </div>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
