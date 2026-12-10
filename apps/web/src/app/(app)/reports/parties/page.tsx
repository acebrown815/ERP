"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { ALL_TIME_FROM, DateRange, usePreviousRange, useReportRange } from "@/components/accounting/report-controls";
import { ExportMenu } from "@/components/erp/export-menu";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { BrokersView } from "@/components/reports/brokers-view";
import { CustomerAnalysisView } from "@/components/reports/customer-analysis";
import { Basis, ChangeText, DrillAmount } from "@/components/reports/shared";
import { Checkbox } from "@/components/ui/input";
import { Card, CardContent, Label } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { useCan } from "@/lib/session";
import { formatAmount, subtract } from "@/lib/money";
import type { PartyReport } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

type View = "customers" | "suppliers" | "brokers";
const VIEWS: { key: View; label: string; financeOnly?: boolean }[] = [
  { key: "customers", label: "Customers (received)" },
  { key: "suppliers", label: "Suppliers (paid)" },
  // Whole networks of customers: the company's figures only, so not in an employee's own-share view.
  { key: "brokers", label: "Brokers", financeOnly: true },
];

/** Money paid out per supplier or payee, with the same range before it for comparison. */
function SupplierPayments() {
  const direction = "pay";
  const { range, setRange, ready } = useReportRange("this_year");
  const q = useQuery({
    queryKey: ["report-party-payments", direction, range],
    queryFn: () => api.get<PartyReport>("/reports/party-payments", { direction, from: range.from, to: range.to }),
    placeholderData: keepPreviousData,
    enabled: ready,
  });
  const r = q.data;
  const comparable = range.from !== ALL_TIME_FROM; // nothing comes before all time
  const [compare, setCompare] = useState(true);
  const prev = usePreviousRange(range);
  const pq = useQuery({
    queryKey: ["report-party-payments", direction, { from: prev.from, to: prev.to }],
    queryFn: () => api.get<PartyReport>("/reports/party-payments", { direction, from: prev.from, to: prev.to }),
    enabled: compare && comparable && ready,
  });
  const before = new Map((pq.data?.rows ?? []).map((x) => [x.party_id ?? "", x.total]));
  const showPrev = compare && comparable && !!pq.data;
  const change = (now: string, then: string | undefined) => subtract(now, then ?? "0");
  const table = useSort(r?.rows, {
    name: (x) => x.party_name,
    payments: (x) => x.payments,
    last: (x) => x.last_payment,
    share: (x) => x.share_pct,
    total: (x) => x.total,
    before: (x) => before.get(x.party_id ?? "") ?? "0",
    change: (x) => change(x.total, before.get(x.party_id ?? "")),
  });
  return (
    <>
      <Card className="mb-4">
        <CardContent className="flex flex-wrap items-start justify-between gap-3 py-4">
          <div className="flex flex-wrap items-center gap-3">
            <DateRange {...range} onChange={setRange} />
            {comparable && (
              <div className="flex items-center gap-2">
                <Checkbox id="cmp" checked={compare} onChange={(e) => setCompare(e.target.checked)} />
                <Label htmlFor="cmp" className="font-normal">Compare with {prev.label}</Label>
              </div>
            )}
            <p className="w-full text-xs text-muted-foreground">{r?.scope === "group" ? "Expenses tagged to your group, and its share of split ones, per supplier, biggest first." : r?.scope === "own" ? "Expenses tagged to you, and your share of split ones, per supplier, biggest first." : "Submitted payments per supplier or payee, in the base currency, biggest first."}<Basis kind="dates" /></p>
          </div>
          <ExportMenu path="/reports/party-payments" params={{ direction, from: range.from, to: range.to }} />
        </CardContent>
      </Card>
      <Card>
        {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !r ? <TableSkeleton /> : r.rows.length === 0 ? (
          <EmptyState title="No payments in this range" />
        ) : (
          <Table>
            <THead>
              <TR>
                <SortTH sort={table.head("name")}>Supplier</SortTH>
                <SortTH sort={table.head("payments")} className="text-right">Payments</SortTH>
                <SortTH sort={table.head("last")} className="text-right">Last</SortTH>
                <SortTH sort={table.head("share")} className="w-1/4">Share</SortTH>
                <SortTH sort={table.head("total")} className="text-right">Total ({r.base_currency})</SortTH>
                {showPrev && (
                  <>
                    <SortTH sort={table.head("before")} className="text-right">{prev.label}</SortTH>
                    <SortTH sort={table.head("change")} className="text-right">Change</SortTH>
                  </>
                )}
              </TR>
            </THead>
            <TBody>
              {table.rows.map((row, i) => (
                <TR key={row.party_id ?? i}>
                  <TD>{row.party_id ? <Link className="font-medium hover:underline" href={`/parties/${row.party_id}`}>{row.party_name}</Link> : <span className="text-muted-foreground">{row.party_name}</span>}</TD>
                  <TD className="tabular text-right">{row.payments}</TD>
                  <TD className="text-right text-sm">{formatDate(row.last_payment)}</TD>
                  <TD>
                    <div className="flex items-center gap-2">
                      <div className="h-2 flex-1 overflow-hidden rounded-full bg-muted"><div className="h-full rounded-full bg-primary" style={{ width: `${Number(row.share_pct)}%` }} /></div>
                      <span className="tabular w-12 text-right text-xs text-muted-foreground">{row.share_pct}%</span>
                    </div>
                  </TD>
                  <TD className="tabular text-right">
                    <DrillAmount plain={r.scope === "own"} value={row.total} drill={{ party_id: row.party_id, direction, from: range.from, to: range.to }} />
                  </TD>
                  {showPrev && (
                    <>
                      <TD className="tabular text-right text-muted-foreground">{formatAmount(before.get(row.party_id ?? "") ?? "0")}</TD>
                      <TD className="whitespace-nowrap text-right"><ChangeText value={change(row.total, before.get(row.party_id ?? ""))} goodWhenUp={false} /></TD>
                    </>
                  )}
                </TR>
              ))}
              <TR className="font-medium"><TD>Total</TD><TD className="tabular text-right">{r.rows.reduce((n, x) => n + x.payments, 0)}</TD><TD /><TD /><TD className="tabular text-right">{formatAmount(r.total)}</TD>{showPrev && <><TD className="tabular text-right">{formatAmount(pq.data!.total)}</TD><TD className="whitespace-nowrap text-right"><ChangeText value={change(r.total, pq.data!.total)} goodWhenUp={false} /></TD></>}</TR>
            </TBody>
          </Table>
        )}
      </Card>
    </>
  );
}

function CustomerSupplierAnalysis() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  // Without reports.financial the API returns the employee's own share (reporting/own.py).
  const can = useCan();
  const own = !can("reports.financial");
  const group = own && can("salary.read", "department"); // a department manager: their group's share
  const views = VIEWS.filter((v) => !(own && v.financeOnly));
  // In the address (?view=suppliers), so the old Customer Analysis and Brokers links and bookmarks open the right view.
  const view: View = views.find((v) => v.key === params.get("view"))?.key ?? "customers";
  const show = (v: View) => router.replace(v === "customers" ? pathname : `${pathname}?view=${v}`, { scroll: false });
  return (
    <>
      <PageHeader
        title="Customer & supplier analysis"
        description={group ? "Your group's share: the revenue credited to you and your members per customer, and the expenses tagged to you per supplier." : own ? "Your own share: the revenue credited to you per customer, and the expenses tagged to you per supplier." : "Who pays you and how dependable they are; who you pay and how that changes; and who brings you customers."}
        actions={
          <div className="flex gap-1 rounded-md border p-0.5 text-sm" role="radiogroup" aria-label="Show">
            {views.map((v) => (
              <button key={v.key} type="button" role="radio" aria-checked={view === v.key} onClick={() => show(v.key)}
                className={cn("rounded px-3 py-1", view === v.key ? "bg-accent font-medium text-accent-foreground" : "text-muted-foreground")}>
                {v.label}
              </button>
            ))}
          </div>
        }
      />
      {view === "customers" ? <CustomerAnalysisView /> : view === "suppliers" ? <SupplierPayments /> : <BrokersView />}
    </>
  );
}

export default function CustomerSupplierAnalysisPage() {
  return (
    <Suspense>
      <CustomerSupplierAnalysis />
    </Suspense>
  );
}
