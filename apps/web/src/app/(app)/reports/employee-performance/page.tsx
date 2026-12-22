"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ClipboardList, Receipt } from "lucide-react";
import Link from "next/link";

import { DateRange, useReportRange } from "@/components/accounting/report-controls";
import { num, PeriodChart, SERIES, Sparkline, StatTile } from "@/components/charts/charts";
import { ExportMenu } from "@/components/erp/export-menu";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Basis, paymentsHref, shortLabel } from "@/components/reports/shared";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatAmount, sign } from "@/lib/money";
import { useCompany } from "@/lib/queries";
import { useCan } from "@/lib/session";
import type { Performance } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Salary above this share of the revenue someone brings in is flagged. */
const HIGH_SALARY_PCT = 50;

export default function EmployeePerformancePage() {
  // Those who review everyone's weekly reports also get each person's weekly progress, beside their figures.
  const weekly = useCan()("work_reports.review", "all");
  const base = useCompany().data?.base_currency ?? "USD";
  const { range, setRange, ready } = useReportRange("last_6");
  const q = useQuery({
    queryKey: ["report-employee-performance", range],
    queryFn: () => api.get<Performance>("/reports/employee-performance", range),
    placeholderData: keepPreviousData,
    enabled: ready,
  });
  const r = q.data;
  const t = r?.totals;
  const sorted = useSort(r?.rows, {
    name: (x) => x.employee_name,
    revenue: (x) => x.gross_revenue,
    expenses: (x) => x.expenses,
    net: (x) => x.net_revenue,
    salary: (x) => x.salary,
    paid: (x) => x.paid,
    balance: (x) => x.balance,
    outside: (x) => x.not_in_salary,
    contribution: (x) => x.contribution,
    pct: (x) => x.salary_pct,
    hours: (x) => x.hours,
    per_hour: (x) => x.revenue_per_hour,
  });
  const first = r?.periods[0];
  const last = r?.periods.at(-1);
  const hasHours = !!t && num(t.hours) > 0;
  const span = first && last ? (first.id === last.id ? first.label : `${first.label} – ${last.label}`) : "";

  return (
    <>
      <PageHeader
        title="Employee performance"
        description={<>What each person brings in, what they cost, and their contribution: what they leave the company ({base}). Net revenue is revenue less their expenses: tagged to them, and their part of expenses split between employees; those in categories marked Not in salary (office costs, base fees) count here but never in salary; salary is what they earned, paid or not; balance owed is salary still unpaid across all periods to date.<Basis kind="periods" /></>}
        actions={
          <>
            <DateRange {...range} onChange={setRange} wholePeriods />
            <ExportMenu path="/reports/employee-performance" params={range} />
            {/* One row per person per salary period, with each period's status: for reconciling salary. */}
            <ExportMenu path="/reports/employee-salary" params={range} label="Salary by period" formats={["csv", "xlsx"]} />
          </>
        }
      />
      {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !r ? <TableSkeleton /> : r.rows.length === 0 || !t ? (
        <EmptyState title="No revenue or salary in these periods" />
      ) : (
        <>
          <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile label="Net revenue" value={formatAmount(t.net_revenue)} unit={base} hint={`${span} · after ${formatAmount(t.expenses)} tagged expenses`} />
            <StatTile label="Salary earned" value={formatAmount(t.salary)} unit={base} hint={span} />
            <StatTile
              label="Contribution"
              value={formatAmount(t.contribution)}
              unit={base}
              tone={sign(t.contribution) < 0 ? "bad" : undefined}
              hint="Net revenue − salary earned"
              spark={<Sparkline values={t.contribution_by_period.map(num)} color={SERIES[2]} label="Contribution per period" />}
            />
            <StatTile
              label="Salary as % of revenue"
              value={t.salary_pct ? `${t.salary_pct}%` : "—"}
              hint={hasHours && t.revenue_per_hour ? `${formatAmount(t.revenue_per_hour)} ${base} revenue per hour logged` : undefined}
            />
          </div>

          <Card className="mb-6">
            <CardHeader><CardTitle>Revenue, salary and contribution, per person</CardTitle><CardDescription>{span}</CardDescription></CardHeader>
            <CardContent>
              <PeriodChart
                label="Net revenue, salary and contribution per employee"
                xKey="name"
                data={r.rows.map((x) => ({ name: x.employee_name, revenue: num(x.net_revenue), salary: num(x.salary), left: num(x.contribution) }))}
                unit={base}
                bars={[
                  { key: "revenue", label: "Net revenue", color: SERIES[0] },
                  { key: "salary", label: "Salary earned", color: SERIES[1] },
                  { key: "left", label: "Contribution", color: SERIES[2] },
                ]}
              />
            </CardContent>
          </Card>

          <Card className="overflow-x-auto">
            <Table>
              <THead>
                <TR>
                  <SortTH sort={sorted.head("name")}>Employee</SortTH>
                  <SortTH sort={sorted.head("revenue")} className="text-right">Revenue</SortTH>
                  <SortTH sort={sorted.head("expenses")} className="text-right">Expenses</SortTH>
                  <SortTH sort={sorted.head("net")} className="text-right">Net revenue</SortTH>
                  <SortTH sort={sorted.head("salary")} className="text-right">Salary</SortTH>
                  <SortTH sort={sorted.head("paid")} className="text-right" title="Salary paid toward these periods">Paid</SortTH>
                  <SortTH sort={sorted.head("balance")} className="text-right" title="Salary still owed to them: all periods to date, not only the ones shown. Negative means paid in advance.">Balance owed</SortTH>
                  <SortTH sort={sorted.head("outside")} className="text-right" title="Of their expenses: those in categories marked Not in salary (office costs, base fees). They count here, never in salary.">Not in salary</SortTH>
                  <SortTH sort={sorted.head("contribution")} className="text-right" title="Net revenue − salary earned: what they leave the company">Contribution</SortTH>
                  <SortTH sort={sorted.head("pct")} className="text-right" title="Salary earned as a share of net revenue">Salary %</SortTH>
                  {hasHours && <SortTH sort={sorted.head("hours")} className="text-right">Hours</SortTH>}
                  {hasHours && <SortTH sort={sorted.head("per_hour")} className="text-right">Revenue / hour</SortTH>}
                  <TH title={r.periods.map((p) => shortLabel(p.label)).join(", ")}>Trend</TH>
                  <TH className="w-8" />
                </TR>
              </THead>
              <TBody>
                {sorted.rows.map((x) => {
                  const high = x.salary_pct !== null && x.salary_pct !== undefined && Number(x.salary_pct) > HIGH_SALARY_PCT;
                  return (
                    <TR key={x.employee_id}>
                      <TD className="whitespace-nowrap">
                        <Link href={`/employees/${x.employee_id}`} className="font-medium hover:underline">{x.employee_name}</Link>
                        {weekly && (
                          <Link href={`/weekly-report/people/${x.employee_id}`} className="ml-1.5 inline-flex align-middle text-muted-foreground hover:text-foreground" title="Weekly report progress" aria-label={`${x.employee_name}: weekly report progress`}>
                            <ClipboardList className="size-3.5" aria-hidden />
                          </Link>
                        )}
                      </TD>
                      <TD className="tabular text-right">{formatAmount(x.gross_revenue)}</TD>
                      <TD className="tabular text-right text-muted-foreground">{formatAmount(x.expenses)}</TD>
                      <TD className={cn("tabular text-right", sign(x.net_revenue) < 0 && "text-destructive")}>{formatAmount(x.net_revenue)}</TD>
                      <TD className="tabular text-right">{formatAmount(x.salary)}</TD>
                      <TD className="tabular text-right">{formatAmount(x.paid)}</TD>
                      <TD className={cn("tabular text-right", sign(x.balance) > 0 ? "font-semibold" : "text-muted-foreground")}>{formatAmount(x.balance)}</TD>
                      <TD className="tabular text-right text-muted-foreground">{formatAmount(x.not_in_salary)}</TD>
                      <TD className={cn("tabular text-right font-medium", sign(x.contribution) < 0 && "text-destructive")}>{formatAmount(x.contribution)}</TD>
                      <TD className={cn("tabular text-right", high && "font-medium text-destructive")} title={high ? `Above ${HIGH_SALARY_PCT}% of what they bring in` : undefined}>
                        {x.salary_pct ? `${x.salary_pct}%` : "—"}
                      </TD>
                      {hasHours && <TD className="tabular text-right text-muted-foreground">{num(x.hours) ? formatAmount(x.hours, 1) : "—"}</TD>}
                      {hasHours && <TD className="tabular text-right">{x.revenue_per_hour ? formatAmount(x.revenue_per_hour) : "—"}</TD>}
                      <TD><Sparkline values={x.contribution_by_period.map(num)} color={SERIES[2]} label={`${x.employee_name}: contribution per period`} /></TD>
                      <TD>
                        {first && last && (
                          <Link href={paymentsHref({ employee_id: x.employee_id, from: first.start_date, to: last.end_date })} title="Payments for this person" aria-label={`Payments for ${x.employee_name}`} className="text-muted-foreground hover:text-foreground">
                            <Receipt className="size-4" />
                          </Link>
                        )}
                      </TD>
                    </TR>
                  );
                })}
                <TR className="font-medium">
                  <TD>Total</TD>
                  <TD className="tabular text-right">{formatAmount(t.gross_revenue)}</TD>
                  <TD className="tabular text-right">{formatAmount(t.expenses)}</TD>
                  <TD className="tabular text-right">{formatAmount(t.net_revenue)}</TD>
                  <TD className="tabular text-right">{formatAmount(t.salary)}</TD>
                  <TD className="tabular text-right">{formatAmount(t.paid)}</TD>
                  <TD className="tabular text-right">{formatAmount(t.balance)}</TD>
                  <TD className="tabular text-right">{formatAmount(t.not_in_salary)}</TD>
                  <TD className={cn("tabular text-right", sign(t.contribution) < 0 && "text-destructive")}>{formatAmount(t.contribution)}</TD>
                  <TD className="tabular text-right">{t.salary_pct ? `${t.salary_pct}%` : "—"}</TD>
                  {hasHours && <TD className="tabular text-right">{num(t.hours) ? formatAmount(t.hours, 1) : "—"}</TD>}
                  {hasHours && <TD className="tabular text-right">{t.revenue_per_hour ? formatAmount(t.revenue_per_hour) : "—"}</TD>}
                  <TD colSpan={2} />
                </TR>
              </TBody>
            </Table>
          </Card>
        </>
      )}
    </>
  );
}
