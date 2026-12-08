"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { num, SERIES, StatTile, TrendChart } from "@/components/charts/charts";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Select } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatAmount } from "@/lib/money";
import type { Forecast } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

const DAYS = [30, 60, 90, 180] as const;

const CONFIDENCE: Record<string, { label: string; variant: "success" | "warning" | "muted"; hint: string }> = {
  steady: { label: "Steady", variant: "success", hint: "Three payments or more, a rhythm that isn't slowing, and an active project" },
  rough: { label: "Rough", variant: "warning", hint: "Two payments only, slowing or shrinking, or no active project left" },
  none: { label: "Not counted on", variant: "muted", hint: "Two or more payments behind its usual rhythm, or a single payment so far" },
};

const short = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" });

/** Money expected in and out, and the cash left week by week, in three cases (reporting/forecast.py). */
export default function ForecastPage() {
  const [days, setDays] = useState<number>(90);
  const q = useQuery({
    queryKey: ["report-forecast", days],
    queryFn: () => api.get<Forecast>("/reports/forecast", { days }),
    placeholderData: keepPreviousData,
  });
  const f = q.data;
  const base = f?.base_currency ?? "";
  const end = f?.horizons.find((h) => h.days === days) ?? f?.horizons.at(-1);

  return (
    <>
      <PageHeader
        title="Cash Forecast"
        description={
          <>
            Money expected in from each customer&apos;s own payment rhythm, money out at the usual rate, and the cash left week by week.{" "}
            <strong>Low</strong> counts steady customers only; <strong>expected</strong> adds rough and overdue ones; <strong>high</strong> also adds open bids at
            interview or offer, at the share of such bids hired over the last year.
          </>
        }
        actions={
          <Select aria-label="Look ahead" value={days} onChange={(e) => setDays(Number(e.target.value))} className="w-36">
            {DAYS.map((d) => <option key={d} value={d}>Next {d} days</option>)}
          </Select>
        }
      />
      {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !f || !end ? <TableSkeleton /> : (
        <div className="flex flex-col gap-6">
          {(f.first_negative_week || f.first_negative_week_low) && (
            <div role="alert" className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/5 p-3 text-sm">
              <AlertTriangle className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden />
              <span>
                {f.first_negative_week
                  ? <>In the expected case, cash runs out in the week of <strong>{formatDate(f.first_negative_week)}</strong>.</>
                  : <>In the low case (steady customers only), cash runs out in the week of <strong>{formatDate(f.first_negative_week_low!)}</strong>.</>}
              </span>
            </div>
          )}
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile label="Cash now" value={formatAmount(f.cash_now, 0)} unit={base} hint={`Salary owed now: ${formatAmount(f.salary_owed, 0)} ${base}`} />
            <StatTile label={`Money in, next ${end.days} days`} value={formatAmount(end.in_expected, 0)} unit={base}
              hint={`Low ${formatAmount(end.in_low, 0)} · high ${formatAmount(end.in_high, 0)}`} />
            <StatTile label={`Money out, next ${end.days} days`} value={formatAmount(end.out, 0)} unit={base} hint={`About ${formatAmount(num(f.out_per_day) * 30, 0)} per 30 days`} />
            <StatTile label={`Cash in ${end.days} days`} value={formatAmount(end.cash_expected, 0)} unit={base} tone={num(end.cash_expected) < 0 ? "bad" : undefined}
              hint={`Low ${formatAmount(end.cash_low, 0)} · high ${formatAmount(end.cash_high, 0)}`} />
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Cash at the end of each week</CardTitle>
              <CardDescription>{base}. Weeks start today.</CardDescription>
            </CardHeader>
            <CardContent>
              <TrendChart
                label="Cash at the end of each week, in three cases"
                unit={base}
                data={f.weeks.map((w) => ({ label: short(w.start), low: num(w.cash_low), expected: num(w.cash_expected), high: num(w.cash_high) }))}
                lines={[
                  { key: "expected", label: "Expected", color: SERIES[0] },
                  { key: "low", label: "Low", color: SERIES[1] },
                  { key: "high", label: "High", color: SERIES[2] },
                ]}
              />
              <details className="mt-3 text-sm">
                <summary className="cursor-pointer text-muted-foreground">Week by week as a table</summary>
                <Table className="mt-2">
                  <THead>
                    <TR>
                      <TH>Week of</TH>
                      <TH className="text-right">In (low / expected / high)</TH>
                      <TH className="text-right">Out</TH>
                      <TH className="text-right">Cash (low / expected / high)</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {f.weeks.map((w) => (
                      <TR key={w.start}>
                        <TD className="whitespace-nowrap">{formatDate(w.start)}</TD>
                        <TD className="tabular text-right">{formatAmount(w.in_low, 0)} / {formatAmount(w.in_expected, 0)} / {formatAmount(w.in_high, 0)}</TD>
                        <TD className="tabular text-right">{formatAmount(w.out, 0)}</TD>
                        <TD className={cn("tabular text-right", num(w.cash_expected) < 0 && "text-destructive")}>
                          {formatAmount(w.cash_low, 0)} / {formatAmount(w.cash_expected, 0)} / {formatAmount(w.cash_high, 0)}
                        </TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              </details>
              <p className="mt-3 text-xs text-muted-foreground">Money out: {f.out_basis}</p>
            </CardContent>
          </Card>

          <Customers f={f} />
          <Pipeline f={f} />
        </div>
      )}
    </>
  );
}

function Customers({ f }: { f: Forecast }) {
  const table = useSort(f.customers, {
    name: (c) => c.name,
    confidence: (c) => c.confidence ?? "z",
    gap: (c) => c.gap_days,
    typical: (c) => c.typical_amount,
    last: (c) => c.last_payment,
    next: (c) => c.next_expected,
    expected: (c) => c.expected_in_horizon,
  });
  return (
    <Card className="overflow-x-auto">
      <CardHeader>
        <CardTitle>Customers</CardTitle>
        <CardDescription>Each customer who paid in the last year, with its rhythm and what it should bring in over the next {f.days} days.</CardDescription>
      </CardHeader>
      {f.customers.length === 0 ? <CardContent><EmptyState title="No customer payments in the last two years" /></CardContent> : (
        <Table>
          <THead>
            <TR>
              <SortTH sort={table.head("name")}>Customer</SortTH>
              <SortTH sort={table.head("confidence")}>Forecast</SortTH>
              <SortTH sort={table.head("gap")} className="text-right" title="Usual days between payments">Every (days)</SortTH>
              <SortTH sort={table.head("typical")} className="text-right" title="About this much each time, from the recent payments">Usually ({f.base_currency})</SortTH>
              <SortTH sort={table.head("last")}>Last paid</SortTH>
              <SortTH sort={table.head("next")}>Next expected</SortTH>
              <SortTH sort={table.head("expected")} className="text-right">Next {f.days} days</SortTH>
            </TR>
          </THead>
          <TBody>
            {table.rows.map((c) => {
              const conf = CONFIDENCE[c.confidence ?? "none"] ?? CONFIDENCE.none!;
              return (
                <TR key={c.party_id}>
                  <TD>
                    <Link href={c.href} className="font-medium hover:underline">{c.name}</Link>
                    {c.note && <span className="block text-xs text-muted-foreground">{c.note}</span>}
                  </TD>
                  <TD><Badge variant={conf.variant} title={conf.hint}>{conf.label}</Badge></TD>
                  <TD className="tabular text-right">{c.gap_days ?? "—"}</TD>
                  <TD className="tabular text-right">{formatAmount(c.typical_amount, 0)}</TD>
                  <TD className="whitespace-nowrap">{formatDate(c.last_payment)}</TD>
                  <TD className={cn("whitespace-nowrap", c.missed > 0 && "font-medium text-destructive")}>
                    {c.next_expected ? formatDate(c.next_expected) : "—"}
                    {c.missed > 0 && <span className="block text-xs">{c.missed === 1 ? "1 payment late" : `${c.missed} payments behind`}</span>}
                  </TD>
                  <TD className="tabular text-right">
                    {num(c.expected_in_horizon) ? formatAmount(c.expected_in_horizon, 0) : "—"}
                    {c.payments_in_horizon > 0 && <span className="block text-xs text-muted-foreground">{c.payments_in_horizon} payment{c.payments_in_horizon === 1 ? "" : "s"}</span>}
                  </TD>
                </TR>
              );
            })}
          </TBody>
        </Table>
      )}
    </Card>
  );
}

function Pipeline({ f }: { f: Forecast }) {
  return (
    <Card className="overflow-x-auto">
      <CardHeader>
        <CardTitle>Open bids (the high case)</CardTitle>
        <CardDescription>
          {f.pipeline.length} bid{f.pipeline.length === 1 ? "" : "s"} at interview or offer, worth {formatAmount(f.pipeline_total, 0)} {f.base_currency} weighted. {f.pipeline_basis}
        </CardDescription>
      </CardHeader>
      {f.pipeline.length > 0 && (
        <Table>
          <THead>
            <TR>
              <TH>Bid</TH>
              <TH>Stage</TH>
              <TH className="text-right">Amount</TH>
              <TH className="text-right">Chance</TH>
              <TH className="text-right">Weighted ({f.base_currency})</TH>
            </TR>
          </THead>
          <TBody>
            {f.pipeline.map((b) => (
              <TR key={b.id}>
                <TD>
                  <span className="font-medium">{b.title}</span>
                  <span className="block text-xs text-muted-foreground">{b.platform}{b.client ? ` · ${b.client}` : ""}</span>
                </TD>
                <TD className="capitalize">{b.status}</TD>
                <TD className="tabular whitespace-nowrap text-right">{b.amount ? `${formatAmount(b.amount, 0)} ${b.currency}${b.rate_type === "hourly" ? "/h" : ""}` : "—"}</TD>
                <TD className="tabular text-right">{b.hire_rate != null ? `${Math.round(num(b.hire_rate) * 100)}%` : "—"}</TD>
                <TD className="tabular text-right">{b.weighted != null ? formatAmount(b.weighted, 0) : <span className="text-xs text-muted-foreground">not valued</span>}</TD>
              </TR>
            ))}
          </TBody>
        </Table>
      )}
    </Card>
  );
}
