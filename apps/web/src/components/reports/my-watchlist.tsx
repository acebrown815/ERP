"use client";

import { useQuery } from "@tanstack/react-query";
import { Briefcase, ChartLine, Handshake, Siren, UserRound } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { StatTile } from "@/components/charts/charts";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { CUSTOMER_STATUS } from "@/components/reports/shared";
import { Button } from "@/components/ui/button";
import { Badge, Card, CardContent } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { formatAmount } from "@/lib/money";
import type { MyPerformance } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

const SEVERITY = {
  high: { label: "Serious", variant: "destructive" },
  medium: { label: "Worth a look", variant: "warning" },
  low: { label: "Minor", variant: "muted" },
} as const;
const KINDS = [
  { key: "you", label: "About you", icon: UserRound },
  { key: "customer", label: "Your customers", icon: Handshake },
  { key: "project", label: "Your projects", icon: Briefcase },
  { key: "incident", label: "Incidents", icon: Siren },
] as const;

type Tab = "now" | "customers" | "projects" | "history";

/** The Watchlist for someone without company-wide reports: what concerns them, and nothing about colleagues. */
type Perf = MyPerformance;
type CustomerRow = { id: string; name: string; status: string | null | undefined; projects: string[]; last90: number };
const SEVERITY_RANK: Record<string, number> = { high: 3, medium: 2, low: 1 };

function CustomersTable({ customers, base }: { customers: CustomerRow[]; base: string }) {
  const table = useSort(customers, {
    name: (c) => c.name,
    status: (c) => (c.status ? CUSTOMER_STATUS[c.status]?.label : null),
    projects: (c) => c.projects.join(", "),
    last90: (c) => c.last90,
  });
  return (
    <Table>
      <THead>
        <TR>
          <SortTH sort={table.head("name")}>Customer</SortTH>
          <SortTH sort={table.head("status")}>Is</SortTH>
          <SortTH sort={table.head("projects")}>Your projects</SortTH>
          <SortTH sort={table.head("last90")} className="text-right">Your revenue, 90 days</SortTH>
        </TR>
      </THead>
      <TBody>
        {table.rows.map((c) => {
          const st = c.status ? CUSTOMER_STATUS[c.status] : undefined;
          return (
            <TR key={c.id}>
              <TD className="font-medium">{c.name}</TD>
              <TD>{st ? <Badge variant={st.variant}>{st.label}</Badge> : "—"}</TD>
              <TD className="text-sm text-muted-foreground">{c.projects.join(", ")}</TD>
              <TD className="tabular text-right">{formatAmount(String(c.last90))} <span className="text-xs text-muted-foreground">{base}</span></TD>
            </TR>
          );
        })}
      </TBody>
    </Table>
  );
}

function ProjectsTable({ projects }: { projects: Perf["projects"] }) {
  const table = useSort(projects, {
    project: (p) => p.project,
    customer: (p) => p.customer,
    state: (p) => (p.lapsed ? 0 : 1),
    last_90: (p) => p.last_90,
    previous_90: (p) => p.previous_90,
  });
  return (
    <Table>
      <THead>
        <TR>
          <SortTH sort={table.head("project")}>Project</SortTH>
          <SortTH sort={table.head("customer")}>Customer</SortTH>
          <SortTH sort={table.head("state")}>State</SortTH>
          <SortTH sort={table.head("last_90")} className="text-right">Your revenue, 90 days</SortTH>
          <SortTH sort={table.head("previous_90")} className="text-right">90 before</SortTH>
        </TR>
      </THead>
      <TBody>
        {table.rows.map((p) => (
          <TR key={p.project_id ?? "none"}>
            <TD>{p.project_id ? <Link href={`/projects/${p.project_id}`} className="font-medium hover:underline">{p.project}</Link> : <span className="text-muted-foreground">{p.project}</span>}</TD>
            <TD>{p.customer ?? "—"}</TD>
            <TD>{p.lapsed ? <Badge variant="destructive">No income for 3 months</Badge> : <Badge variant="success">Active</Badge>}</TD>
            <TD className="tabular text-right">{formatAmount(p.last_90)}</TD>
            <TD className="tabular text-right text-muted-foreground">{formatAmount(p.previous_90)}</TD>
          </TR>
        ))}
      </TBody>
    </Table>
  );
}

function HistoryTable({ history }: { history: Perf["history"] }) {
  const table = useSort(history, {
    title: (h) => h.title,
    severity: (h) => SEVERITY_RANK[h.severity] ?? 0,
    from: (h) => h.first_seen,
    until: (h) => h.resolved_on ?? "9999-12-31", // still open: the latest
  });
  return (
    <Table>
      <THead>
        <TR>
          <SortTH sort={table.head("title")}>Finding</SortTH>
          <SortTH sort={table.head("severity")}>Seriousness</SortTH>
          <SortTH sort={table.head("from")}>From</SortTH>
          <SortTH sort={table.head("until")}>Until</SortTH>
        </TR>
      </THead>
      <TBody>
        {table.rows.map((h, i) => {
          const sev = SEVERITY[h.severity as keyof typeof SEVERITY] ?? SEVERITY.low;
          return (
            <TR key={`${h.first_seen}-${h.title}-${i}`}>
              <TD><span className="font-medium">{h.title}</span><span className="block text-xs text-muted-foreground">{h.detail}</span></TD>
              <TD><Badge variant={sev.variant}>{sev.label}</Badge></TD>
              <TD className="whitespace-nowrap">{formatDate(h.first_seen)}</TD>
              <TD className="whitespace-nowrap">{h.resolved_on ? formatDate(h.resolved_on) : <Badge variant="outline">Still open</Badge>}</TD>
            </TR>
          );
        })}
      </TBody>
    </Table>
  );
}

export function MyWatchlist() {
  const q = useQuery({ queryKey: ["my-performance"], queryFn: () => api.get<MyPerformance>("/reports/me/performance"), retry: false });
  const [tab, setTab] = useState<Tab>("now");
  const [kind, setKind] = useState<string | null>(null);
  const a = q.data;

  const header = (
    <PageHeader
      title="Watchlist"
      description="What to keep an eye on about you, and the customers and projects your revenue depends on. Only your own figures are shown; customers and projects are described by how they are doing."
      actions={<Button variant="outline" asChild><Link href="/reports/me"><ChartLine /> My performance</Link></Button>}
    />
  );
  if (q.isError) {
    return (
      <>
        {header}
        {q.error instanceof ApiError && q.error.status === 404 ? (
          <EmptyState title="Nothing to watch" description="Your sign-in isn't linked to an employee record with revenue." />
        ) : <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      </>
    );
  }
  if (!a) return <>{header}<TableSkeleton /></>;

  const customers = new Map<string, { name: string; status: string | null | undefined; projects: string[]; last90: number }>();
  for (const p of a.projects) {
    if (!p.customer_id) continue;
    const c = customers.get(p.customer_id) ?? { name: p.customer ?? "?", status: p.customer_status, projects: [], last90: 0 };
    c.projects.push(p.project);
    c.last90 += Number(p.last_90);
    customers.set(p.customer_id, c);
  }
  const shown = a.signals.filter((s) => !kind || s.kind === kind);
  const count = (k: string) => a.signals.filter((s) => s.kind === k).length;
  const serious = (k: string) => a.signals.filter((s) => s.kind === k && s.severity === "high").length;
  const base = a.base_currency;

  return (
    <>
      {header}
      <div role="tablist" aria-label="Show" className="mb-4 flex w-fit flex-wrap gap-1 rounded-lg border bg-card p-1">
        {([["now", `Findings (${a.signals.length})`], ["customers", `My customers (${customers.size})`], ["projects", `My projects (${a.projects.length})`], ["history", "History"]] as const).map(([k, text]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
            className={cn("rounded-md px-3 py-1.5 text-sm", tab === k ? "bg-accent font-medium text-accent-foreground" : "text-muted-foreground hover:text-foreground")}>
            {text}
          </button>
        ))}
      </div>

      {tab === "now" && (
        <>
          <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {KINDS.map((k) => (
              <button key={k.key} type="button" aria-pressed={kind === k.key} onClick={() => setKind(kind === k.key ? null : k.key)}
                className={cn("rounded-lg text-left ring-primary transition-shadow focus-visible:outline-none focus-visible:ring-2", kind === k.key && "ring-2")}>
                <StatTile label={k.label} value={String(count(k.key))} tone={serious(k.key) ? "bad" : undefined}
                  hint={count(k.key) === 0 ? "Nothing unusual" : serious(k.key) ? `${serious(k.key)} serious` : "None serious"} />
              </button>
            ))}
          </div>
          {shown.length === 0 ? (
            <EmptyState title="Nothing unusual" description="You, your customers and your projects are within their usual range, and no unusual payments involve you." />
          ) : (
            <ul className="flex flex-col gap-3">
              {shown.map((s, i) => {
                const k = KINDS.find((x) => x.key === s.kind) ?? KINDS[0];
                const sev = SEVERITY[s.severity as keyof typeof SEVERITY] ?? SEVERITY.low;
                return (
                  <li key={i}>
                    <Card>
                      <CardContent className="flex items-start gap-3 py-4">
                        <k.icon className="mt-0.5 size-5 shrink-0 text-muted-foreground" aria-label={k.label} />
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-medium">{s.title}</span>
                            <Badge variant={sev.variant}>{sev.label}</Badge>
                          </div>
                          {s.detail && <p className="mt-1 text-sm text-muted-foreground">{s.detail}</p>}
                          {s.since && <p className="mt-1 text-xs text-muted-foreground">Flagged since {formatDate(s.since)}</p>}
                        </div>
                      </CardContent>
                    </Card>
                  </li>
                );
              })}
            </ul>
          )}
        </>
      )}

      {tab === "customers" && (
        <Card className="overflow-x-auto">
          <p className="border-b px-4 py-3 text-sm text-muted-foreground">The customers your revenue came from in the last 180 days, and how each is paying the company.</p>
          {customers.size === 0 ? <EmptyState title="No customers in the last 180 days" /> : (
            <CustomersTable customers={[...customers.entries()].map(([id, c]) => ({ id, ...c }))} base={base} />
          )}
        </Card>
      )}

      {tab === "projects" && (
        <Card className="overflow-x-auto">
          <p className="border-b px-4 py-3 text-sm text-muted-foreground">Your projects with revenue in the last 180 days: your share of it, and whether the project is still bringing money in.</p>
          {a.projects.length === 0 ? <EmptyState title="No projects with revenue in the last 180 days" /> : (
            <ProjectsTable projects={a.projects} />
          )}
        </Card>
      )}

      {tab === "history" && (
        <Card className="overflow-x-auto">
          <p className="border-b px-4 py-3 text-sm text-muted-foreground">Everything the Watchlist has found about you, newest first, including what has gone away.</p>
          {a.history.length === 0 ? <EmptyState title="Never flagged" /> : (
            <HistoryTable history={a.history} />
          )}
        </Card>
      )}
    </>
  );
}
