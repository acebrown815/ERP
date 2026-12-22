"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { DateRange, useReportRange } from "@/components/accounting/report-controls";
import { Delta, num, PeriodChart, SERIES, Sparkline, StatTile } from "@/components/charts/charts";
import { ExportMenu } from "@/components/erp/export-menu";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { type OwnerSelection, OwnerSelect } from "@/components/reports/owner-select";
import { Basis, DrillAmount, shortLabel } from "@/components/reports/shared";
import { periodRange } from "@/components/salary/shared";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { formatAmount, sign, sum } from "@/lib/money";
import { useCan } from "@/lib/session";
import type { Employee, GroupDashboard, MonthlySummary } from "@/lib/types";
import { cn } from "@/lib/utils";

type Month = MonthlySummary["rows"][number];

// Expenses plus the salary earned in the month (paid or not), for the company and for employees alike.
const costs = (r: Month) => sum([r.expenses, r.salary_calculated]);

function Margin({ value }: { value: string | null | undefined }) {
  if (value === null || value === undefined) return <span className="text-muted-foreground">—</span>;
  return <span className={cn("tabular", sign(value) < 0 && "text-destructive")}>{value}%</span>;
}

export default function MonthlySummaryPage() {
  const can = useCan();
  const { range, setRange, ready } = useReportRange("last_12");
  // Without reports.financial (an employee): only their own months, no company view and no picker. A department
  // manager: their group's months (them and their members) together.
  const financial = can("reports.financial");
  const group = !financial && can("salary.read", "department");
  const me = useQuery({ queryKey: ["employee", "me"], queryFn: () => api.get<Employee>("/employees/me"), enabled: !financial && !group, retry: false });
  const dashboard = useQuery({ queryKey: ["dashboard", "department"], queryFn: () => api.get<GroupDashboard>("/dashboard/department"), enabled: group });
  const [chosen, setSelection] = useState<OwnerSelection>({ employeeIds: [], unassigned: false });
  const selection: OwnerSelection = financial
    ? chosen
    : { employeeIds: group ? dashboard.data?.members.map((m) => m.employee_id) ?? [] : me.data ? [me.data.id] : [], unassigned: false };
  const params = {
    ...(selection.employeeIds.length ? { employee_ids: selection.employeeIds.join(",") } : {}),
    ...(selection.unassigned ? { unassigned: "true" } : {}),
  };
  // Load every month once, so any range can be compared with the same span just before it.
  const q = useQuery({
    queryKey: ["report-monthly", "all", selection],
    queryFn: () => api.get<MonthlySummary>("/reports/monthly-summary", { periods: 0, ...params }),
    placeholderData: keepPreviousData,
    enabled: ready && (financial || (group ? !!dashboard.data : !!me.data)),
  });
  const r = q.data;
  // A selection of employees and/or "Not assigned" rather than the whole company.
  const emp = !!r && (r.employee_ids.length > 0 || r.unassigned);
  const picked = r ? [...r.employee_names, ...(r.unassigned ? ["Not assigned"] : [])] : [];
  // Payments can be filtered to one employee only.
  const drillEmployee = r && r.employee_ids.length === 1 && !r.unassigned ? r.employee_ids[0] : null;
  const canDrill = financial || ["payments.create", "salary.read", "revenue.read"].some((p) => can(p)); // who can open Payment Entries
  const cost = (m: Month) => costs(m);
  const L = emp
    ? { income: "Revenue", profit: "Contribution", salary: "Salary earned", costsHint: "Expenses + salary earned" }
    : { income: "Income", profit: "Profit", salary: "Salary earned", costsHint: "Expenses + salary earned" };
  const all = r?.rows ?? [];
  // Every salary period the chosen dates touch, in full.
  const touched = (m: Month) => m.end_date >= range.from && m.start_date <= range.to;
  const first = all.findIndex(touched);
  const rows = all.filter(touched);
  // Tiles follow the selected range, compared with the same number of months just before it.
  const totals = (ms: Month[]) => ({
    income: sum(ms.map((m) => m.income)),
    costs: sum(ms.map(cost)),
    profit: sum(ms.map((m) => m.profit)),
  });
  const total = totals(rows);
  // Compared with the same number of months just before.
  const earlier = first > 0 ? all.slice(0, first).slice(-rows.length) : [];
  const prev = rows.length && earlier.length === rows.length ? totals(earlier) : null;
  const margin = num(total.income) > 0 ? (num(total.profit) / num(total.income)) * 100 : null;
  const span = rows.length === 0 ? "" : rows.length === 1 ? rows[0]!.label : `${rows[0]!.label} – ${rows.at(-1)!.label}`;
  const soFar = rows.at(-1)?.in_progress ? `Includes ${rows.at(-1)!.label} so far` : undefined;
  const trend = (f: (m: Month) => string) => rows.map((m) => num(f(m)));
  // Newest first until a column is clicked.
  const table = useSort([...rows].reverse(), {
    month: (m) => m.start_date,
    income: (m) => m.income,
    expenses: (m) => m.expenses,
    hires: (m) => m.hired_manager_pay ?? "0",
    salary_paid: (m) => m.salary_paid,
    profit: (m) => m.profit,
    margin: (m) => m.margin_pct,
    salary_earned: (m) => m.salary_calculated,
    cash_in: (m) => m.cash_in,
    cash_out: (m) => m.cash_out,
    closing: (m) => m.closing_cash,
  });
  const vsPrev = rows.length === 1 ? "vs the month before" : `vs the ${rows.length} months before`;
  const base = r?.base_currency ?? "";
  // What the selected employees paid their hires in the range. It's already part of their expenses.
  const hirePay = [...rows.flatMap((m) => m.hire_payments ?? []).reduce((byHire, p) => {
    const seen = byHire.get(p.hire_id);
    return byHire.set(p.hire_id, { name: p.hire_name, amount: sum([seen?.amount ?? "0", p.amount]) });
  }, new Map<string, { name: string; amount: string }>())].map(([id, x]) => ({ id, ...x }));
  const showHires = emp && hirePay.length > 0;

  const chartData = rows.map((m) => ({
    label: shortLabel(m.label),
    income: num(m.income),
    expenses: num(m.expenses),
    salary: num(m.salary_calculated),
    profit: num(m.profit),
  }));

  return (
    <>
      <PageHeader
        title={emp ? `Monthly summary · ${picked.length > 3 ? `${picked.length} selected` : picked.join(", ")}` : "Monthly summary"}
        description={<>{
          emp
            ? "Per employee: revenue credited to them, expenses tagged to them plus their share of split expenses (Not in salary categories included), and salary earned. Not assigned: company income and expenses nobody carries. Several selected are added together."
            : "Income, costs and profit per month. Click an amount to see the payments behind it."
        }<Basis kind="periods" /></>}
        actions={
          <>
            {financial && can("salary.read") && (
              <div className="w-56">
                <OwnerSelect value={selection} onChange={setSelection} />
              </div>
            )}
            <DateRange {...range} onChange={setRange} wholePeriods />
            <ExportMenu path="/reports/monthly-summary" params={{ ...range, ...params }} />
          </>
        }
      />
      {/* The ["employee", "me"] query is shared with other pages: a 404 cached there by a user who reads the
          company view must not show here, and a failed request is not the same as an unlinked sign-in. */}
      {!financial && me.isError && me.error instanceof ApiError && me.error.status === 404 ? (
        <EmptyState title="Your sign-in isn't linked to an employee" description="Ask an administrator to link your account to your employee record." />
      ) : !financial && me.isError ? <ErrorState error={me.error} onRetry={() => me.refetch()} /> : dashboard.isError ? <ErrorState error={dashboard.error} onRetry={() => dashboard.refetch()} /> : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !r ? <TableSkeleton /> : rows.length === 0 ? (
        <EmptyState title="No salary periods in these dates" description="Choose a longer range, or one that starts after the first salary period." />
      ) : (
        <>
          <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile
              label={`${L.income} · ${span}`}
              value={formatAmount(total.income)}
              unit={base}
              hint={soFar}
              delta={prev && <Delta current={num(total.income)} previous={num(prev.income)} suffix={vsPrev} />}
              spark={<Sparkline values={trend((m) => m.income)} color={SERIES[0]} label={`${L.income} per month, ${span}`} />}
            />
            <StatTile
              label={`Costs · ${span}`}
              value={formatAmount(total.costs)}
              unit={base}
              hint={L.costsHint}
              delta={prev && <Delta current={num(total.costs)} previous={num(prev.costs)} suffix={vsPrev} goodWhenUp={false} />}
              spark={<Sparkline values={trend(cost)} color={SERIES[1]} label={`Costs per month, ${span}`} />}
            />
            <StatTile
              label={`${L.profit} · ${span}`}
              value={formatAmount(total.profit)}
              unit={base}
              tone={sign(total.profit) < 0 ? "bad" : undefined}
              hint={margin !== null ? `${margin.toFixed(1)}% margin` : undefined}
              delta={prev && <Delta current={num(total.profit)} previous={num(prev.profit)} suffix={vsPrev} />}
              spark={<Sparkline values={trend((m) => m.profit)} color={SERIES[3]} label={`${L.profit} per month, ${span}`} />}
            />
            <StatTile
              label={`Monthly average · ${span}`}
              value={formatAmount((num(total.profit) / rows.length).toFixed(2))}
              unit={base}
              tone={sign(total.profit) < 0 ? "bad" : undefined}
              hint={`${L.profit} per month on ${formatAmount((num(total.income) / rows.length).toFixed(2))} ${L.income.toLowerCase()}`}
            />
          </div>

          <Card className="mb-6">
            <CardHeader><CardTitle>{L.income}, costs and {L.profit.toLowerCase()}</CardTitle></CardHeader>
            <CardContent>
              <PeriodChart
                label={`${L.income}, expenses, salary and ${L.profit.toLowerCase()} per month`}
                data={chartData}
                unit={base}
                bars={[
                  { key: "income", label: L.income, color: SERIES[0] },
                  { key: "expenses", label: "Expenses", color: SERIES[1], stack: "cost" },
                  { key: "salary", label: L.salary, color: SERIES[2], stack: "cost" },
                ]}
                line={{ key: "profit", label: L.profit, color: SERIES[3] }}
              />
              {rows.at(-1)?.in_progress && <p className="mt-2 text-xs text-muted-foreground">{rows.at(-1)!.label} is still in progress: its figures are so far.</p>}
            </CardContent>
          </Card>

          {showHires && (
            <Card className="mb-6">
              <CardHeader><CardTitle>Hired managers · {span}</CardTitle></CardHeader>
              <CardContent>
                <ul className="flex flex-col gap-1 text-sm">
                  {hirePay.map((h) => (
                    <li key={h.id} className="flex justify-between gap-3">
                      <span>{h.name}</span>
                      <span className="tabular">{formatAmount(h.amount)} {base}</span>
                    </li>
                  ))}
                </ul>
                <p className="mt-3 text-xs text-muted-foreground">Already included in Expenses above. It comes off revenue before salary is calculated.</p>
              </CardContent>
            </Card>
          )}

          <Card className="overflow-x-auto">
            <Table>
              <THead>
                <TR>
                  <SortTH sort={table.head("month")}>Month</SortTH>
                  <SortTH sort={table.head("income")} className="text-right">{L.income}</SortTH>
                  <SortTH sort={table.head("expenses")} className="text-right" title={emp ? "Employees: expenses tagged to them plus their share of split expenses. Not assigned: expenses nobody carries" : undefined}>Expenses</SortTH>
                  {showHires && <SortTH sort={table.head("hires")} className="text-right" title="Paid to hired managers. Already included in Expenses">Of which hired managers</SortTH>}
                  <SortTH sort={table.head("salary_paid")} className="text-right" title={emp ? "Paid toward this month's salary, whenever it was paid" : "Salary paid out in the month, for whichever month it was earned. Profit uses salary earned"}>Salary paid</SortTH>
                  <SortTH sort={table.head("profit")} className="text-right" title={emp ? "Revenue − expenses − salary earned: what they leave the company" : "Income − expenses − salary earned"}>{L.profit}</SortTH>
                  <SortTH sort={table.head("margin")} className="text-right">Margin</SortTH>
                  <SortTH sort={table.head("salary_earned")} className="text-right" title="Salary earned by employees in the month (paid or not)">Salary earned</SortTH>
                  {!emp && (
                    <>
                      <SortTH sort={table.head("cash_in")} className="text-right" title="Money that came into bank, cash and wallets">Cash in</SortTH>
                      <SortTH sort={table.head("cash_out")} className="text-right" title="Money that left bank, cash and wallets">Cash out</SortTH>
                      <SortTH sort={table.head("closing")} className="text-right" title="Bank, cash and wallets at the end of the month, as recorded">Closing cash</SortTH>
                    </>
                  )}
                </TR>
              </THead>
              <TBody>
                {table.rows.map((row) => {
                  const range = { from: row.start_date, to: row.end_date, employee_id: drillEmployee };
                  const drillable = canDrill && (!emp || !!drillEmployee);
                  return (
                    <TR key={row.label}>
                      <TD className="whitespace-nowrap">
                        <span className="font-medium">{row.label}</span>{" "}
                        <span className="text-xs text-muted-foreground">{periodRange(row)}{row.in_progress ? " · so far" : row.status === "closed" ? " · closed" : ""}</span>
                      </TD>
                      <TD className="tabular text-right">{drillable ? <DrillAmount value={row.income} drill={{ ...range, direction: "receive" }} /> : formatAmount(row.income)}</TD>
                      <TD className="tabular text-right">{drillable ? <DrillAmount value={row.expenses} drill={{ ...range, direction: "pay" }} /> : formatAmount(row.expenses)}</TD>
                      {showHires && <TD className="tabular text-right text-muted-foreground">{formatAmount(row.hired_manager_pay ?? "0")}</TD>}
                      <TD className="tabular text-right text-muted-foreground">{formatAmount(row.salary_paid)}</TD>
                      <TD className={cn("tabular text-right font-medium", sign(row.profit) < 0 && "text-destructive")}>{formatAmount(row.profit)}</TD>
                      <TD className="text-right"><Margin value={row.margin_pct} /></TD>
                      <TD className="tabular text-right">{formatAmount(row.salary_calculated)}</TD>
                      {!emp && (
                        <>
                          <TD className="tabular text-right">{formatAmount(row.cash_in)}</TD>
                          <TD className="tabular text-right">{formatAmount(row.cash_out)}</TD>
                          <TD className={cn("tabular text-right", sign(row.closing_cash) < 0 && "text-destructive")}>{formatAmount(row.closing_cash)}</TD>
                        </>
                      )}
                    </TR>
                  );
                })}
                <TR className="font-medium">
                  <TD>Total, {rows.length} months ({base})</TD>
                  <TD className="tabular text-right">{formatAmount(sum(rows.map((m) => m.income)))}</TD>
                  <TD className="tabular text-right">{formatAmount(sum(rows.map((m) => m.expenses)))}</TD>
                  {showHires && <TD className="tabular text-right">{formatAmount(sum(rows.map((m) => m.hired_manager_pay ?? "0")))}</TD>}
                  <TD className="tabular text-right">{formatAmount(sum(rows.map((m) => m.salary_paid)))}</TD>
                  <TD className={cn("tabular text-right", sign(sum(rows.map((m) => m.profit))) < 0 && "text-destructive")}>{formatAmount(sum(rows.map((m) => m.profit)))}</TD>
                  <TD />
                  <TD className="tabular text-right">{formatAmount(sum(rows.map((m) => m.salary_calculated)))}</TD>
                  {!emp && (
                    <>
                      <TD className="tabular text-right">{formatAmount(sum(rows.map((m) => m.cash_in)))}</TD>
                      <TD className="tabular text-right">{formatAmount(sum(rows.map((m) => m.cash_out)))}</TD>
                      <TD />
                    </>
                  )}
                </TR>
              </TBody>
            </Table>
          </Card>
        </>
      )}
    </>
  );
}
