"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { use } from "react";

import { Delta, num, PeriodChart, SERIES, StatTile } from "@/components/charts/charts";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { FindingHistory } from "@/components/reports/finding-history";
import { CUSTOMER_STATUS, shortLabel } from "@/components/reports/shared";
import { Button } from "@/components/ui/button";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatAmount, sign } from "@/lib/money";
import type { EmployeeAnalysis } from "@/lib/types";
import { cn } from "@/lib/utils";

export default function EmployeeAnalysisPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const q = useQuery({ queryKey: ["employee-analysis", id], queryFn: () => api.get<EmployeeAnalysis>(`/reports/employees/${id}/analysis`) });
  const a = q.data;
  const base = a?.base_currency ?? "";
  const current = a?.findings.filter((f) => !f.resolved_on) ?? [];
  const projects = useSort(a?.projects, {
    project: (p) => p.project,
    customer: (p) => p.customer,
    status: (p) => (p.customer_status ? CUSTOMER_STATUS[p.customer_status]?.label : null),
    last_90: (p) => p.last_90,
    previous_90: (p) => p.previous_90,
    share: (p) => p.share_pct,
  });
  // Newest first until a column is clicked.
  const months = useSort(a ? [...a.months].reverse() : undefined, {
    month: (m) => m.start_date,
    revenue: (m) => m.revenue,
    expenses: (m) => m.expenses,
    net: (m) => m.net,
    salary: (m) => m.salary,
    contribution: (m) => m.contribution,
    salary_pct: (m) => m.salary_pct,
  });

  return (
    <>
      <PageHeader
        title={a ? `${a.name}: analysis` : "Analysis"}
        description="Their months, what their revenue depends on, and what the Watchlist has said about them. Months are salary periods; the 90-day figures run up to today."
        actions={<Button variant="outline" asChild><Link href={`/employees/${id}`}><ArrowLeft /> Profile</Link></Button>}
      />
      {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !a ? <TableSkeleton /> : (
        <>
          <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile label="Revenue, last 90 days" value={formatAmount(a.last_90)} unit={base}
              delta={<Delta current={num(a.last_90)} previous={num(a.previous_90)} suffix="vs the 90 days before" />} />
            <StatTile label={`Revenue, ${a.months.length} months`} value={formatAmount(a.revenue_12)} unit={base} hint="Credited to them" />
            <StatTile label={`Salary earned, ${a.months.length} months`} value={formatAmount(a.salary_12)} unit={base} />
            <StatTile label={`Contribution, ${a.months.length} months`} value={formatAmount(a.contribution_12)} unit={base}
              tone={sign(a.contribution_12) < 0 ? "bad" : undefined} hint="Net revenue − salary earned" />
          </div>

          {current.length > 0 && (
            <Card className="mb-6 border-warning/50">
              <CardHeader><CardTitle>On the Watchlist now</CardTitle></CardHeader>
              <CardContent>
                <ul className="flex flex-col gap-1 text-sm">
                  {current.map((f) => <li key={f.id}><span className="font-medium">{f.title}</span> · {f.detail}</li>)}
                </ul>
              </CardContent>
            </Card>
          )}

          <Card className="mb-6">
            <CardHeader><CardTitle>Month by month</CardTitle><CardDescription>Revenue credited to them, their expenses (tagged to them and their share of split ones, Not in salary categories included), and salary earned.</CardDescription></CardHeader>
            <CardContent>
              <PeriodChart
                label={`${a.name}: revenue, expenses, salary and contribution per month`}
                data={a.months.map((m) => ({ label: shortLabel(m.label), revenue: num(m.revenue), expenses: num(m.expenses), salary: num(m.salary), contribution: num(m.contribution) }))}
                unit={base}
                bars={[
                  { key: "revenue", label: "Revenue", color: SERIES[0] },
                  { key: "expenses", label: "Expenses", color: SERIES[1], stack: "cost" },
                  { key: "salary", label: "Salary earned", color: SERIES[2], stack: "cost" },
                ]}
                line={{ key: "contribution", label: "Contribution", color: SERIES[3] }}
              />
            </CardContent>
          </Card>

          <Card className="mb-6 overflow-x-auto">
            <CardHeader>
              <CardTitle>What their revenue depends on</CardTitle>
              <CardDescription>Per project, the last 90 days against the 90 before, and how each customer is paying the company.</CardDescription>
            </CardHeader>
            {a.projects.length === 0 ? <EmptyState title="No revenue in the last 180 days" /> : (
              <Table>
                <THead>
                  <TR>
                    <SortTH sort={projects.head("project")}>Project</SortTH><SortTH sort={projects.head("customer")}>Customer</SortTH><SortTH sort={projects.head("status")}>Customer is</SortTH>
                    <SortTH sort={projects.head("last_90")} className="text-right">Last 90 days</SortTH><SortTH sort={projects.head("previous_90")} className="text-right">90 before</SortTH><SortTH sort={projects.head("share")} className="text-right">Share</SortTH>
                  </TR>
                </THead>
                <TBody>
                  {projects.rows.map((p) => {
                    const st = p.customer_status ? CUSTOMER_STATUS[p.customer_status] : undefined;
                    return (
                      <TR key={p.project_id ?? "none"}>
                        <TD>{p.project_id ? <Link href={`/projects/${p.project_id}`} className="font-medium hover:underline">{p.project}</Link> : <span className="text-muted-foreground">{p.project}</span>}</TD>
                        <TD>{p.customer_id ? <Link href={`/parties/${p.customer_id}`} className="hover:underline">{p.customer}</Link> : "—"}</TD>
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

          <Card className="mb-6 overflow-x-auto">
            <CardHeader><CardTitle>Months</CardTitle></CardHeader>
            <Table>
              <THead>
                <TR>
                  <SortTH sort={months.head("month")}>Month</SortTH><SortTH sort={months.head("revenue")} className="text-right">Revenue</SortTH><SortTH sort={months.head("expenses")} className="text-right">Expenses</SortTH><SortTH sort={months.head("net")} className="text-right">Net</SortTH>
                  <SortTH sort={months.head("salary")} className="text-right">Salary earned</SortTH><SortTH sort={months.head("contribution")} className="text-right">Contribution</SortTH><SortTH sort={months.head("salary_pct")} className="text-right" title="Salary earned as a share of net revenue">Salary %</SortTH>
                </TR>
              </THead>
              <TBody>
                {months.rows.map((m) => (
                  <TR key={m.label}>
                    <TD className="whitespace-nowrap font-medium">{m.label}{m.in_progress && <span className="ml-1 text-xs font-normal text-muted-foreground">so far</span>}</TD>
                    <TD className="tabular text-right">{formatAmount(m.revenue)}</TD>
                    <TD className="tabular text-right text-muted-foreground">{formatAmount(m.expenses)}</TD>
                    <TD className="tabular text-right">{formatAmount(m.net)}</TD>
                    <TD className="tabular text-right">{formatAmount(m.salary)}</TD>
                    <TD className={cn("tabular text-right font-medium", sign(m.contribution) < 0 && "text-destructive")}>{formatAmount(m.contribution)}</TD>
                    <TD className="tabular text-right">{m.salary_pct ? `${m.salary_pct}%` : "—"}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </Card>

          <Card className="overflow-x-auto">
            <CardHeader><CardTitle>Watchlist history</CardTitle><CardDescription>Everything the Watchlist has found about {a.name}, including what has gone away.</CardDescription></CardHeader>
            {a.findings.length === 0 ? <CardContent><p className="text-sm text-muted-foreground">Never flagged.</p></CardContent> : <FindingHistory rows={a.findings} showSubject={false} />}
          </Card>
        </>
      )}
    </>
  );
}
