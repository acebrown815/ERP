"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { num, PeriodChart, SERIES } from "@/components/charts/charts";
import { PageHeader } from "@/components/erp/page-header";
import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { ExportMenu } from "@/components/erp/export-menu";
import { Basis } from "@/components/reports/shared";
import { PROJECT_STATUS, ProjectStatusBadge } from "@/components/projects/project-dialog";
import { ProgressBar } from "@/components/projects/shared";
import { Select } from "@/components/ui/input";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatAmount, sign, sum } from "@/lib/money";
import type { ProjectFinancials } from "@/lib/types";
import { cn } from "@/lib/utils";

export default function ProjectFinancialsPage() {
  const [status, setStatus] = useState("");
  const q = useQuery({
    queryKey: ["project-profitability", status],
    queryFn: () => api.get<ProjectFinancials[]>("/reports/project-profitability", { status: status || undefined }),
  });
  const rows = q.data ?? [];
  // Hours columns only once someone logs time on tasks.
  const hasHours = rows.some((r) => sign(r.logged_hours));
  const total = (k: "revenue" | "direct_expenses" | "salary_paid" | "profit_cash" | "salary_owed" | "profit_incl_owed") => sum(rows.map((r) => r[k]));
  const table = useSort(rows, {
    project: (r) => r.name,
    revenue: (r) => r.revenue,
    expenses: (r) => r.direct_expenses,
    salary_paid: (r) => r.salary_paid,
    profit: (r) => r.profit_cash,
    salary_owed: (r) => r.salary_owed,
    profit_owed: (r) => r.profit_incl_owed,
    budget: (r) => r.budget_remaining,
    hours: (r) => r.logged_hours,
    per_hour: (r) => r.revenue_per_hour,
    progress: (r) => r.completion_pct,
  });
  return (
    <>
      <PageHeader
        title="Project financials"
        description={<>Profit per project from the ledger: revenue received minus direct expenses and salary paid. Salary earned but not yet paid is shown separately.<Basis kind="all" /></>}
        actions={
          <>
            <Select aria-label="Status" className="w-40" value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All statuses</option>
              {Object.entries(PROJECT_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            </Select>
            <ExportMenu path="/reports/project-profitability" params={{ status: status || undefined }} />
          </>
        }
      />
      {rows.some((r) => sign(r.revenue) || sign(r.direct_expenses) || sign(r.salary_paid)) && (
        <Card className="mb-6">
          <CardHeader><CardTitle>Profit by project</CardTitle><CardDescription>Most profitable first (cash basis).</CardDescription></CardHeader>
          <CardContent>
            <PeriodChart
              label="Revenue, costs and profit per project"
              xKey="name"
              data={rows.slice(0, 12).map((r) => ({ name: r.name.length > 18 ? `${r.name.slice(0, 17)}…` : r.name, revenue: num(r.revenue), costs: num(r.budget_used), profit: num(r.profit_cash) }))}
              unit={rows[0]?.base_currency}
              bars={[
                { key: "revenue", label: "Revenue", color: SERIES[0] },
                { key: "costs", label: "Expenses + salary paid", color: SERIES[1] },
                { key: "profit", label: "Profit", color: SERIES[2] },
              ]}
            />
            {rows.length > 12 && <p className="mt-2 text-xs text-muted-foreground">Top 12 of {rows.length}; all are in the table.</p>}
          </CardContent>
        </Card>
      )}
      <Card className="overflow-x-auto">
        {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !q.data ? <TableSkeleton /> : (
          <Table>
            <THead>
              <TR>
                <SortTH sort={table.head("project")}>Project</SortTH>
                <SortTH sort={table.head("revenue")} className="text-right">Revenue</SortTH>
                <SortTH sort={table.head("expenses")} className="text-right">Expenses</SortTH>
                <SortTH sort={table.head("salary_paid")} className="text-right">Salary paid</SortTH>
                <SortTH sort={table.head("profit")} className="text-right">Profit (cash)</SortTH>
                <SortTH sort={table.head("salary_owed")} className="text-right">Salary owed</SortTH>
                <SortTH sort={table.head("profit_owed")} className="text-right">Profit after owed</SortTH>
                <SortTH sort={table.head("budget")} className="text-right">Budget left</SortTH>
                {hasHours && <SortTH sort={table.head("hours")} className="text-right" title="Hours logged on tasks, and share of the estimate">Hours</SortTH>}
                {hasHours && <SortTH sort={table.head("per_hour")} className="text-right">Revenue / hour</SortTH>}
                <SortTH sort={table.head("progress")}>Progress</SortTH>
              </TR>
            </THead>
            <TBody>
              {table.rows.map((r) => (
                <TR key={r.project_id}>
                  <TD>
                    <Link href={`/projects/${r.project_id}?tab=financials`} className="font-medium hover:underline">{r.name}</Link>
                    <span className="block text-xs text-muted-foreground">
                      {r.number}{r.customer_name ? ` · ${r.customer_name}` : ""} · <ProjectStatusBadge status={r.status} lapsed={r.lapsed} />
                    </span>
                  </TD>
                  <TD className="tabular text-right">{formatAmount(r.revenue)}</TD>
                  <TD className="tabular text-right text-muted-foreground">{formatAmount(r.direct_expenses)}</TD>
                  <TD className="tabular text-right text-muted-foreground">{formatAmount(r.salary_paid)}</TD>
                  <TD className={cn("tabular text-right font-medium", sign(r.profit_cash) < 0 && "text-destructive")}>
                    {formatAmount(r.profit_cash)}
                    {r.margin_pct != null && <span className="block text-xs font-normal text-muted-foreground">{r.margin_pct}%</span>}
                  </TD>
                  <TD className="tabular text-right text-muted-foreground">{formatAmount(r.salary_owed)}</TD>
                  <TD className={cn("tabular text-right", sign(r.profit_incl_owed) < 0 && "text-destructive")}>{formatAmount(r.profit_incl_owed)}</TD>
                  <TD className={cn("tabular text-right", r.budget_remaining != null && sign(r.budget_remaining) < 0 && "text-destructive")}>
                    {r.budget_remaining != null ? formatAmount(r.budget_remaining) : "—"}
                  </TD>
                  {hasHours && (
                    <TD className="tabular whitespace-nowrap text-right">
                      {sign(r.logged_hours) ? formatAmount(r.logged_hours, 1) : "—"}
                      {r.hours_used_pct && <span className={cn("block text-xs", Number(r.hours_used_pct) > 100 ? "text-destructive" : "text-muted-foreground")}>{r.hours_used_pct}% of estimate</span>}
                    </TD>
                  )}
                  {hasHours && <TD className="tabular text-right">{r.revenue_per_hour ? formatAmount(r.revenue_per_hour) : "—"}</TD>}
                  <TD className="w-36"><ProgressBar value={r.completion_pct} /></TD>
                </TR>
              ))}
              {rows.length > 1 && (
                <TR className="font-medium">
                  <TD>Total ({rows[0]?.base_currency})</TD>
                  <TD className="tabular text-right">{formatAmount(total("revenue"))}</TD>
                  <TD className="tabular text-right">{formatAmount(total("direct_expenses"))}</TD>
                  <TD className="tabular text-right">{formatAmount(total("salary_paid"))}</TD>
                  <TD className="tabular text-right">{formatAmount(total("profit_cash"))}</TD>
                  <TD className="tabular text-right">{formatAmount(total("salary_owed"))}</TD>
                  <TD className="tabular text-right">{formatAmount(total("profit_incl_owed"))}</TD>
                  <TD />
                  {hasHours && <TD />}
                  {hasHours && <TD />}
                  <TD />
                </TR>
              )}
            </TBody>
          </Table>
        )}
      </Card>
    </>
  );
}
