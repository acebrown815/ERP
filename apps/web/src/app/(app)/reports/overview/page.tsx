"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Info } from "lucide-react";
import Link from "next/link";

import { num, PeriodChart, SERIES, StatTile } from "@/components/charts/charts";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Basis, shortLabel } from "@/components/reports/shared";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { formatAmount, sign, sum } from "@/lib/money";
import { overviewFindings, type Tone } from "@/lib/overview";
import type { CashFlow, CompanyDashboard, CustomerAnalysis, MonthlySummary, Page, ProjectFinancials, Trends, Watchlist } from "@/lib/types";
import { cn } from "@/lib/utils";

const TONE: Record<Tone, { icon: typeof Info; className: string; label: string }> = {
  good: { icon: CheckCircle2, className: "text-success", label: "Good" },
  bad: { icon: AlertTriangle, className: "text-warning", label: "Needs attention" },
  info: { icon: Info, className: "text-muted-foreground", label: "For information" },
};

/** A tile's hint that opens the report with the detail. */
function TileLink({ href, children }: { href: string; children: React.ReactNode }) {
  return <Link href={href} className="hover:text-foreground hover:underline">{children} →</Link>;
}

export default function OverviewPage() {
  // The detailed reports this page summarises; each finding links back to one of them.
  const months = useQuery({ queryKey: ["report-monthly", "all", { employeeIds: [], unassigned: false }], queryFn: () => api.get<MonthlySummary>("/reports/monthly-summary", { periods: 0 }) });
  const cash = useQuery({ queryKey: ["overview", "cash-flow"], queryFn: () => api.get<CashFlow>("/reports/cash-flow", { periods: 12 }) });
  const customers = useQuery({ queryKey: ["overview", "customers"], queryFn: () => api.get<CustomerAnalysis>("/reports/customers", { periods: 12 }) });
  const expenses = useQuery({ queryKey: ["overview", "expense-trends"], queryFn: () => api.get<Trends>("/reports/trends", { kind: "expense", periods: 3 }) });
  const projects = useQuery({ queryKey: ["overview", "projects"], queryFn: () => api.get<ProjectFinancials[]>("/reports/project-profitability", { status: "active" }) });
  const dashboard = useQuery({ queryKey: ["dashboard", "company"], queryFn: () => api.get<CompanyDashboard>("/dashboard/company") });
  const watchlist = useQuery({ queryKey: ["report-watchlist"], queryFn: () => api.get<Watchlist>("/reports/watchlist") });
  // Only the count: active staff, hired managers not included.
  const staff = useQuery({
    queryKey: ["overview", "employees"],
    queryFn: () => api.get<Page<unknown>>("/employees", { status: "active", hired: false, page_size: 1 }),
    retry: false,
  });

  const m = months.data;
  const base = m?.base_currency ?? "";
  const rows = m?.rows ?? [];
  const cashNow = cash.data?.runway.cash_now;
  const d = dashboard.data;
  const cust = customers.data;
  const findings = m
    ? overviewFindings({
        base,
        months: rows,
        cashNow,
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
          {/* Money, then people and projects. */}
          <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {/* Income and profit are in the chart and the findings below; the tiles add what they don't show. */}
            <StatTile
              label="Cash now"
              value={cashNow !== undefined ? formatAmount(cashNow) : cash.isError ? "—" : undefined}
              unit={base}
              tone={cashNow !== undefined && sign(cashNow) <= 0 ? "bad" : undefined}
              hint={<TileLink href="/reports/cash-flow">All money accounts at today&apos;s rates</TileLink>}
            />
            <StatTile
              label="Active customers"
              value={cust ? String(cust.rows.filter((r) => r.status === "active" || r.status === "new").length) : customers.isError ? "—" : undefined}
              tone={cust && cust.rows.some((r) => r.status === "lapsing") ? "bad" : undefined}
              hint={
                <TileLink href="/reports/parties">
                  {cust
                    ? `Paid in the last ${cust.lapsing_days} days · ${cust.rows.filter((r) => r.status === "new").length} new · ${cust.rows.filter((r) => r.status === "lapsing").length} going quiet`
                    : "Customers who paid recently"}
                </TileLink>
              }
            />
            <StatTile
              label="Active employees"
              value={staff.data ? String(staff.data.total) : staff.isError ? "—" : undefined}
              hint={<TileLink href="/employees">{d ? `${formatAmount(d.salary_projected)} ${base} salary earned this period so far` : "Staff, not hired managers"}</TileLink>}
            />
            <StatTile
              label="Active projects"
              value={d ? String(d.projects_active) : dashboard.isError ? "—" : undefined}
              tone={d && d.at_risk.length > 0 ? "bad" : undefined}
              hint={
                <TileLink href="/projects/financials">
                  {d ? `${d.at_risk.length} at risk · ${d.tasks_overdue} task${d.tasks_overdue === 1 ? "" : "s"} overdue` : "Projects with status Active"}
                </TileLink>
              }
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
