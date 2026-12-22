"use client";

import { useQuery } from "@tanstack/react-query";
import { Briefcase, ClipboardList, Handshake, Siren, UserRound } from "lucide-react";
import Link from "next/link";

import { Delta, num, PeriodChart, SERIES, StatTile } from "@/components/charts/charts";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { CUSTOMER_STATUS, shortLabel } from "@/components/reports/shared";
import { Button } from "@/components/ui/button";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { formatAmount, sign } from "@/lib/money";
import type { MyPerformance } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

const SEVERITY = {
  high: { label: "Serious", variant: "destructive" },
  medium: { label: "Worth a look", variant: "warning" },
  low: { label: "Minor", variant: "muted" },
} as const;
const KIND_ICON = { you: UserRound, customer: Handshake, project: Briefcase, incident: Siren } as const;

export default function MyPerformancePage() {
  const q = useQuery({ queryKey: ["my-performance"], queryFn: () => api.get<MyPerformance>("/reports/me/performance"), retry: false });
  const a = q.data;
  const base = a?.base_currency ?? "";
  const span = a?.months.length === 1 ? "1 month" : `${a?.months.length ?? 0} months`;
  const projects = useSort(a?.projects, {
    project: (p) => p.project,
    customer: (p) => p.customer,
    status: (p) => (p.customer_status ? CUSTOMER_STATUS[p.customer_status]?.label : null),
    last_90: (p) => p.last_90,
    previous_90: (p) => p.previous_90,
    share: (p) => p.share_pct,
  });
  // Newest first; "Month" sorts by date, not by name.
  const months = useSort(
    (a?.months ?? []).map((m, i) => ({ ...m, i })).reverse(),
    { month: (m) => m.i, revenue: (m) => m.revenue, expenses: (m) => m.expenses, net: (m) => m.net, salary: (m) => m.salary, contribution: (m) => m.contribution },
  );

  if (q.isError) {
    if (q.error instanceof ApiError && q.error.status === 404) {
      return (
        <>
          <PageHeader title="My performance" />
          <EmptyState title="Nothing to show" description="Your sign-in isn't linked to an employee record with revenue." />
        </>
      );
    }
    return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  }

  return (
    <>
      <PageHeader
        title="My performance"
        description="Your own revenue, the projects and customers it comes from, and what to keep an eye on. Months are salary periods; the 90-day figures run up to today."
        actions={a && <Button variant="outline" asChild><Link href={`/weekly-report/people/${a.employee_id}`}><ClipboardList /> Weekly report progress</Link></Button>}
      />
      {!a ? <TableSkeleton /> : (
        <>
          <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile label="Your revenue, last 90 days" value={formatAmount(a.last_90)} unit={base}
              delta={<Delta current={num(a.last_90)} previous={num(a.previous_90)} suffix="vs the 90 days before" />} />
            <StatTile label={`Revenue, ${span}`} value={formatAmount(a.revenue_12)} unit={base} hint="Credited to you" />
            {a.shows_salary ? (
              <>
                <StatTile label={`Salary earned, ${span}`} value={formatAmount(a.salary_12 ?? "0")} unit={base} />
                <StatTile label={`Contribution, ${span}`} value={formatAmount(a.contribution_12 ?? "0")} unit={base}
                  tone={sign(a.contribution_12 ?? "0") < 0 ? "bad" : undefined} hint="Net revenue − salary earned" />
              </>
            ) : (
              <>
                <StatTile label={`Expenses, ${span}`} value={formatAmount(a.expenses_12)} unit={base} hint="Tagged to you, and your share of split ones" />
                <StatTile label="Customers" value={a.customers} hint="Your revenue came from, last 180 days" />
              </>
            )}
          </div>

          <Card className="mb-6">
            <CardHeader>
              <CardTitle>To keep an eye on</CardTitle>
              <CardDescription>About you, and about the customers and projects your revenue depends on.</CardDescription>
            </CardHeader>
            <CardContent>
              {a.signals.length === 0 ? (
                <p className="text-sm text-muted-foreground">Nothing at the moment.</p>
              ) : (
                <ul className="flex flex-col divide-y">
                  {a.signals.map((s, i) => {
                    const Icon = KIND_ICON[s.kind as keyof typeof KIND_ICON] ?? UserRound;
                    const sev = SEVERITY[s.severity as keyof typeof SEVERITY] ?? SEVERITY.low;
                    return (
                      <li key={i} className="flex items-start gap-3 py-2.5 text-sm">
                        <Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
                        <div className="min-w-0 flex-1">
                          <p className="font-medium">{s.title}</p>
                          {s.detail && <p className="text-muted-foreground">{s.detail}</p>}
                        </div>
                        <div className="flex shrink-0 flex-col items-end gap-1">
                          <Badge variant={sev.variant}>{sev.label}</Badge>
                          {s.since && <span className="text-xs text-muted-foreground">since {formatDate(s.since)}</span>}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </CardContent>
          </Card>

          <Card className="mb-6">
            <CardHeader>
              <CardTitle>Month by month</CardTitle>
              <CardDescription>Revenue credited to you, your expenses (tagged to you and your share of split ones){a.shows_salary ? ", and salary earned" : ""}.</CardDescription>
            </CardHeader>
            <CardContent>
              <PeriodChart
                label="Your revenue, expenses and salary per month"
                data={a.months.map((m) => ({ label: shortLabel(m.label), revenue: num(m.revenue), expenses: num(m.expenses), salary: num(m.salary), contribution: num(m.contribution) }))}
                unit={base}
                bars={[
                  { key: "revenue", label: "Revenue", color: SERIES[0] },
                  { key: "expenses", label: "Expenses", color: SERIES[1], stack: "cost" },
                  ...(a.shows_salary ? [{ key: "salary", label: "Salary earned", color: SERIES[2], stack: "cost" }] : []),
                ]}
                line={a.shows_salary ? { key: "contribution", label: "Contribution", color: SERIES[3] } : undefined}
              />
            </CardContent>
          </Card>

          <Card className="mb-6 overflow-x-auto">
            <CardHeader>
              <CardTitle>Your projects and customers</CardTitle>
              <CardDescription>Your revenue per project, the last 90 days against the 90 before, and how each customer is paying.</CardDescription>
            </CardHeader>
            {a.projects.length === 0 ? <EmptyState title="No revenue in the last 180 days" /> : (
              <Table>
                <THead>
                  <TR>
                    <SortTH sort={projects.head("project")}>Project</SortTH>
                    <SortTH sort={projects.head("customer")}>Customer</SortTH>
                    <SortTH sort={projects.head("status")}>Customer is</SortTH>
                    <SortTH sort={projects.head("last_90")} className="text-right">Last 90 days</SortTH>
                    <SortTH sort={projects.head("previous_90")} className="text-right">90 before</SortTH>
                    <SortTH sort={projects.head("share")} className="text-right">Share</SortTH>
                  </TR>
                </THead>
                <TBody>
                  {projects.rows.map((p) => {
                    const st = p.customer_status ? CUSTOMER_STATUS[p.customer_status] : undefined;
                    return (
                      <TR key={p.project_id ?? "none"}>
                        <TD>
                          {p.project_id ? <Link href={`/projects/${p.project_id}`} className="font-medium hover:underline">{p.project}</Link> : <span className="text-muted-foreground">{p.project}</span>}
                          {p.lapsed && <Badge variant="destructive" className="ml-2">No income for 3 months</Badge>}
                        </TD>
                        <TD>{p.customer ?? "—"}</TD>
                        <TD>{st ? <Badge variant={st.variant}>{st.label}</Badge> : "—"}</TD>
                        <TD className="tabular text-right">
                          {formatAmount(p.last_90)}
                          {p.change_pct != null && <span className={cn("ml-1 text-xs", Number(p.change_pct) < 0 ? "text-destructive" : "text-success")}>{Number(p.change_pct) > 0 ? "+" : ""}{p.change_pct}%</span>}
                        </TD>
                        <TD className="tabular text-right text-muted-foreground">{formatAmount(p.previous_90)}</TD>
                        <TD className="tabular text-right">{p.share_pct ? `${p.share_pct}%` : "—"}</TD>
                      </TR>
                    );
                  })}
                </TBody>
              </Table>
            )}
          </Card>

          <Card className="overflow-x-auto">
            <CardHeader><CardTitle>Months</CardTitle></CardHeader>
            <Table>
              <THead>
                <TR>
                  <SortTH sort={months.head("month")}>Month</SortTH>
                  <SortTH sort={months.head("revenue")} className="text-right">Revenue</SortTH>
                  <SortTH sort={months.head("expenses")} className="text-right">Expenses</SortTH>
                  <SortTH sort={months.head("net")} className="text-right">Net</SortTH>
                  {a.shows_salary && (
                    <>
                      <SortTH sort={months.head("salary")} className="text-right">Salary earned</SortTH>
                      <SortTH sort={months.head("contribution")} className="text-right">Contribution</SortTH>
                    </>
                  )}
                </TR>
              </THead>
              <TBody>
                {months.rows.map((m) => (
                  <TR key={m.label}>
                    <TD className="whitespace-nowrap font-medium">{m.label}{m.in_progress && <span className="ml-1 text-xs font-normal text-muted-foreground">so far</span>}</TD>
                    <TD className="tabular text-right">{formatAmount(m.revenue)}</TD>
                    <TD className="tabular text-right text-muted-foreground">{formatAmount(m.expenses)}</TD>
                    <TD className="tabular text-right">{formatAmount(m.net)}</TD>
                    {a.shows_salary && (
                      <>
                        <TD className="tabular text-right">{formatAmount(m.salary)}</TD>
                        <TD className={cn("tabular text-right font-medium", sign(m.contribution) < 0 && "text-destructive")}>{formatAmount(m.contribution)}</TD>
                      </>
                    )}
                  </TR>
                ))}
              </TBody>
            </Table>
          </Card>
        </>
      )}
    </>
  );
}
