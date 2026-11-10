"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Info } from "lucide-react";
import Link from "next/link";

import { Delta, num, PeriodChart, SERIES, StatTile } from "@/components/charts/charts";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Basis, shortLabel } from "@/components/reports/shared";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { formatAmount, sign, sum } from "@/lib/money";
import { lastTwo, overviewFindings, type Tone } from "@/lib/overview";
import type { CashFlow, CompanyDashboard, CustomerAnalysis, MonthlySummary, ProjectFinancials, Trends, Watchlist } from "@/lib/types";
import { cn } from "@/lib/utils";

const TONE: Record<Tone, { icon: typeof Info; className: string; label: string }> = {
  good: { icon: CheckCircle2, className: "text-success", label: "Good" },
  bad: { icon: AlertTriangle, className: "text-warning", label: "Needs attention" },
  info: { icon: Info, className: "text-muted-foreground", label: "For information" },
};

export default function OverviewPage() {
  // The detailed reports this page summarises; each finding links back to one of them.
  const months = useQuery({ queryKey: ["report-monthly", "all", { employeeIds: [], unassigned: false }], queryFn: () => api.get<MonthlySummary>("/reports/monthly-summary", { periods: 0 }) });
  const cash = useQuery({ queryKey: ["overview", "cash-flow"], queryFn: () => api.get<CashFlow>("/reports/cash-flow", { periods: 12 }) });
  const customers = useQuery({ queryKey: ["overview", "customers"], queryFn: () => api.get<CustomerAnalysis>("/reports/customers", { periods: 12 }) });
  const expenses = useQuery({ queryKey: ["overview", "expense-trends"], queryFn: () => api.get<Trends>("/reports/trends", { kind: "expense", periods: 3 }) });
  const projects = useQuery({ queryKey: ["overview", "projects"], queryFn: () => api.get<ProjectFinancials[]>("/reports/project-profitability", { status: "active" }) });
  const dashboard = useQuery({ queryKey: ["dashboard", "company"], queryFn: () => api.get<CompanyDashboard>("/dashboard/company") });
  const watchlist = useQuery({ queryKey: ["report-watchlist"], queryFn: () => api.get<Watchlist>("/reports/watchlist") });

  const m = months.data;
  const base = m?.base_currency ?? "";
  const rows = m?.rows ?? [];
  const { last: lastDone, before: beforeDone, current } = lastTwo(rows);
  // Until a month has finished, the one in progress, so far.
  const last = lastDone ?? current;
  const before = lastDone ? beforeDone : undefined;
  const soFar = !lastDone && !!current;
  const run = cash.data?.runway;
  const findings = m
    ? overviewFindings({
        base,
        months: rows,
        runway: run,
        customers: customers.data,
        expenses: expenses.data,
        projects: projects.data,
        salaryOwed: dashboard.data?.salary_owed,
        watchlist: watchlist.data?.flags,
      })
    : [];
  const recent = rows.slice(-12);
  const loadingMore = [cash, customers, expenses, projects, dashboard, watchlist].some((q) => q.isLoading);

  return (
    <>
      <PageHeader
        title="Overview"
        description={<>How the company is doing, in a few numbers and sentences. Each one links to the report with the detail.<Basis kind="periods" /></>}
      />
      {months.isError ? <ErrorState error={months.error} onRetry={() => months.refetch()} /> : !m ? <TableSkeleton /> : rows.length === 0 ? (
        <EmptyState title="Nothing to report yet" description="The overview starts once the first salary period has payments in it." />
      ) : (
        <>
          <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile
              label={last ? `Income · ${last.label}` : "Income"}
              value={formatAmount(last?.income ?? "0")}
              unit={base}
              hint={soFar ? "So far this month" : "Last full month"}
              delta={last && before && <Delta current={num(last.income)} previous={num(before.income)} suffix={`vs ${before.label}`} />}
            />
            <StatTile
              label={last ? `Profit · ${last.label}` : "Profit"}
              value={formatAmount(last?.profit ?? "0")}
              unit={base}
              tone={last && sign(last.profit) < 0 ? "bad" : undefined}
              hint={last?.margin_pct ? `${last.margin_pct}% margin` : "Income − expenses − salary paid"}
              delta={last && before && <Delta current={num(last.profit)} previous={num(before.profit)} suffix={`vs ${before.label}`} />}
            />
            <StatTile
              label="Cash now"
              value={run ? formatAmount(run.cash_now) : "…"}
              unit={base}
              tone={run && sign(run.cash_now) <= 0 ? "bad" : undefined}
              hint="All money accounts at today's rates"
            />
            <StatTile
              label="Runway"
              value={!run ? "…" : sign(run.cash_now) <= 0 ? "—" : run.months_net ? `${run.months_net} months` : run.basis_periods ? "Cash is growing" : "—"}
              tone={run?.months_net && Number(run.months_net) < 6 ? "bad" : undefined}
              hint={run?.basis_periods ? `At the pace of the last ${run.basis_periods} full months` : "Needs a full month of figures"}
            />
          </div>

          <div className="grid gap-6 xl:grid-cols-[3fr_2fr]">
            <Card>
              <CardHeader>
                <CardTitle>What to know</CardTitle>
                <CardDescription>{loadingMore ? "Still reading the other reports…" : "From the reports below, most recent month first."}</CardDescription>
              </CardHeader>
              <CardContent>
                <ul className="flex flex-col divide-y">
                  {findings.map((f, i) => {
                    const t = TONE[f.tone];
                    return (
                      <li key={i} className="flex items-start gap-3 py-3 text-sm">
                        <t.icon className={cn("mt-0.5 size-4 shrink-0", t.className)} aria-label={t.label} />
                        <span className="min-w-0 flex-1">{f.text}</span>
                        <Link href={f.href} className="shrink-0 whitespace-nowrap text-xs text-primary hover:underline">{f.link} →</Link>
                      </li>
                    );
                  })}
                </ul>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>{recent.length === 1 ? "This month" : `The last ${recent.length} months`}</CardTitle>
                <CardDescription>
                  Income, costs and profit. {formatAmount(sum(recent.map((r) => r.income)))} {base} in over {recent.length === 1 ? "this month" : "these months"}.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <PeriodChart
                  label="Income, expenses, salary paid and profit per month"
                  data={recent.map((r) => ({ label: shortLabel(r.label), income: num(r.income), expenses: num(r.expenses), salary: num(r.salary_paid), profit: num(r.profit) }))}
                  unit={base}
                  bars={[
                    { key: "income", label: "Income", color: SERIES[0] },
                    { key: "expenses", label: "Expenses", color: SERIES[1], stack: "cost" },
                    { key: "salary", label: "Salary paid", color: SERIES[2], stack: "cost" },
                  ]}
                  line={{ key: "profit", label: "Profit", color: SERIES[3] }}
                />
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </>
  );
}
