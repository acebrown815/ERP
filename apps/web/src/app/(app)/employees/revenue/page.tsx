"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { DateRange, useReportRange } from "@/components/accounting/report-controls";
import { ExportMenu } from "@/components/erp/export-menu";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { periodRange } from "@/components/salary/shared";
import { Card } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatAmount, sign } from "@/lib/money";
import { useCompany } from "@/lib/queries";
import type { Sorter } from "@/lib/sort";
import type { RevenueReport } from "@/lib/types";

type Row = RevenueReport["rows"][number];

export default function RevenueContributionsPage() {
  const base = useCompany().data?.base_currency ?? "USD";
  const { range, setRange, ready } = useReportRange("last_6");
  const q = useQuery({
    queryKey: ["report-employee-revenue", range],
    queryFn: () => api.get<RevenueReport>("/reports/employee-revenue", range),
    placeholderData: keepPreviousData,
    enabled: ready,
  });
  const r = q.data;
  // One sortable column per salary period, by its position.
  const byPeriod: Record<string, Sorter<Row>> = Object.fromEntries((r?.periods ?? []).map((_, i) => [`p${i}`, (row: Row) => row.by_period[i]]));
  const table = useSort<Row, string>(r?.rows, { employee: (row) => row.employee_name, total: (row) => row.total, ...byPeriod });
  return (
    <>
      <PageHeader
        title="Revenue contributions"
        description={`Net revenue per employee per salary period (${base}): customer payments split to them, minus their expenses: tagged to them, and their share of expenses split between employees (categories marked Not in salary are left out). Periods follow the salary cycle (Settings → Salary Cycle), not calendar months.`}
        actions={
          <>
            <DateRange {...range} onChange={setRange} wholePeriods />
            <ExportMenu path="/reports/employee-revenue" params={range} />
          </>
        }
      />
      <Card className="overflow-x-auto">
        {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !r ? <TableSkeleton /> : r.rows.length === 0 ? (
          <EmptyState title="No revenue credited in these periods" />
        ) : (
          <Table>
            <THead>
              <TR>
                <SortTH sort={table.head("employee")}>Employee</SortTH>
                {r.periods.map((p, i) => (
                  <SortTH key={p.id} sort={table.head(`p${i}`)} className="text-right">
                    <span className="flex flex-col items-end">
                      <span className="block">{p.label}</span>
                      <span className="block text-[11px] font-normal normal-case tracking-normal">{periodRange(p)}</span>
                    </span>
                  </SortTH>
                ))}
                <SortTH sort={table.head("total")} className="text-right">Total</SortTH>
              </TR>
            </THead>
            <TBody>
              {table.rows.map((row) => (
                <TR key={row.employee_id}>
                  <TD><Link href={`/employees/${row.employee_id}`} className="font-medium hover:underline">{row.employee_name}</Link></TD>
                  {row.by_period.map((v, i) => (
                    <TD key={i} className="text-right align-top">
                      <span className={`tabular block ${sign(v) < 0 ? "text-destructive" : sign(v) ? "" : "text-muted-foreground"}`}>{formatAmount(v)}</span>
                      {sign(row.expenses_by_period[i]) !== 0 && (
                        <span className="tabular block text-xs text-muted-foreground">
                          {formatAmount(row.gross_by_period[i])} − {formatAmount(row.expenses_by_period[i])}
                        </span>
                      )}
                    </TD>
                  ))}
                  <TD className={`tabular text-right font-medium ${sign(row.total) < 0 ? "text-destructive" : ""}`}>{formatAmount(row.total)}</TD>
                </TR>
              ))}
              <TR className="font-medium">
                <TD>Total</TD>
                {r.totals.map((v, i) => <TD key={i} className="tabular text-right">{formatAmount(v)}</TD>)}
                <TD className="tabular text-right">{formatAmount(r.total)}</TD>
              </TR>
            </TBody>
          </Table>
        )}
      </Card>
    </>
  );
}
