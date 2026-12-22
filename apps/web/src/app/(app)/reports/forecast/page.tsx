"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { num, type Row, SERIES, type Series, StatTile, TrendChart } from "@/components/charts/charts";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Select } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatAmount } from "@/lib/money";
import type { Forecast, ForecastCheck } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

const CONFIDENCE: Record<string, { label: string; variant: "success" | "warning" | "muted"; hint: string }> = {
  steady: { label: "Steady", variant: "success", hint: "Three payments or more, a rhythm that isn't slowing, and an active project" },
  rough: { label: "Rough", variant: "warning", hint: "Two payments only, slowing or shrinking, or no active project left" },
  none: { label: "Not counted on", variant: "muted", hint: "Two or more payments behind its usual rhythm, or a single payment so far" },
};

const short = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" });
const money = (v: string | number) => formatAmount(String(v), 0);

/** Money customers pay: the last 13 weeks as they went and the next 13 as forecast, in three cases (reporting/forecast.py). */
export default function ForecastPage() {
  const q = useQuery({ queryKey: ["report-forecast"], queryFn: () => api.get<Forecast>("/reports/forecast") });
  const f = q.data;
  const base = f?.base_currency ?? "";
  const month = f?.horizons.find((h) => h.days === 30);
  const end = f?.horizons.at(-1);

  return (
    <>
      <PageHeader
        title="Revenue Forecast"
        description={
          <>
            What customers pay: the last 13 weeks as they went, and the next 13 as expected. <strong>Low</strong>: only customers paying now, at the share of
            their usual rhythm that past forecasts saw come in. <strong>Expected</strong>: also new business at its usual share of recent revenue.{" "}
            <strong>High</strong>: also open bids at interview or offer.
          </>
        }
      />
      {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !f || !end || !month ? <TableSkeleton /> : (
        <div className="flex flex-col gap-6">
          <Tiles f={f} month={month} end={end} />

          <Card>
            <CardHeader>
              <CardTitle>Revenue each week</CardTitle>
              <CardDescription>{base}. Solid: as it went. Dashed: forecast.</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-6">
              <TrendChart label="Revenue each week, the last 13 and the next 13" unit={base} data={inRows(f)} lines={lines(f)}
                markX={{ x: short(f.weeks[0]!.end), label: "Forecast" }} />
              <WeekTable f={f} />
              <p className="text-xs text-muted-foreground">New business: {f.new_business_basis}</p>
            </CardContent>
          </Card>

          <Check />
          <Customers f={f} />
          <Pipeline f={f} />
        </div>
      )}
    </>
  );
}

type Horizon = Forecast["horizons"][number];

function Tiles({ f, month, end }: { f: Forecast; month: Horizon; end: Horizon }) {
  const base = f.base_currency;
  const past = f.history.reduce((t, w) => t + num(w.money_in), 0);
  const recent = f.history.slice(-4).reduce((t, w) => t + num(w.money_in), 0);
  const change = past ? Math.round(((num(end.in_expected) - past) / past) * 100) : null;
  const cases = (h: Horizon) => `Low ${money(h.in_low)}${f.has_pipeline ? ` · high ${money(h.in_high)}` : ""}`;
  const counted = f.customers.filter((c) => c.confidence !== null).length;
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <StatTile label="Last 13 weeks" value={money(past)} unit={base} hint={`Last 4 weeks: ${money(recent)} ${base}`} />
      <StatTile label="Next 30 days" value={money(month.in_expected)} unit={base} hint={cases(month)} />
      <StatTile label="Next 13 weeks" value={money(end.in_expected)} unit={base} tone={change !== null && change < 0 ? "bad" : undefined}
        hint={`${cases(end)}${change === null ? "" : ` · ${change > 0 ? "+" : ""}${change}% on the last 13 weeks`}`} />
      <StatTile label="From customers paying now" value={money(end.in_low)} unit={base}
        hint={`${counted} customer${counted === 1 ? "" : "s"} counted on: ${money(end.rhythm)} if all keep their rhythm, cut to what past forecasts saw come`} />
    </div>
  );
}

function lines(f: Forecast): Series[] {
  const out: Series[] = [
    { key: "actual", label: "As it went", color: SERIES[0] },
    { key: "expected", label: "Expected", color: SERIES[1], dashed: true },
    { key: "low", label: "Low (no new work)", color: SERIES[2], dashed: true },
  ];
  if (f.has_pipeline) out.push({ key: "high", label: "High (open bids won)", color: SERIES[3], dashed: true });
  return out;
}

function inRows(f: Forecast): Row[] {
  return [
    ...f.history.map((w) => ({ label: short(w.end), actual: num(w.money_in), expected: null, low: null, high: null })),
    ...f.weeks.map((w) => ({ label: short(w.end), actual: null, expected: num(w.in_expected), low: num(w.in_low), high: f.has_pipeline ? num(w.in_high) : null })),
  ];
}

function WeekTable({ f }: { f: Forecast }) {
  const cols = f.has_pipeline ? 5 : 4;
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-muted-foreground">Week by week as a table</summary>
      <Table className="mt-2">
        <THead>
          <TR>
            <TH>Week of</TH>
            <TH className="text-right">Low</TH>
            <TH className="text-right">Expected</TH>
            {f.has_pipeline && <TH className="text-right">High</TH>}
            <TH className="text-right" title="Of the expected case, from customers not counted on now">New business</TH>
          </TR>
        </THead>
        <TBody>
          <TR><TD colSpan={cols} className="bg-muted/40 text-xs font-medium text-muted-foreground">As it went</TD></TR>
          {f.history.map((w) => (
            <TR key={w.start}>
              <TD className="whitespace-nowrap">{formatDate(w.start)}</TD>
              <TD colSpan={cols - 2} className="tabular text-right">{money(w.money_in)}</TD>
              <TD />
            </TR>
          ))}
          <TR><TD colSpan={cols} className="bg-muted/40 text-xs font-medium text-muted-foreground">Forecast</TD></TR>
          {f.weeks.map((w) => (
            <TR key={w.start}>
              <TD className="whitespace-nowrap">{formatDate(w.start)}</TD>
              <TD className="tabular text-right">{money(w.in_low)}</TD>
              <TD className="tabular text-right">{money(w.in_expected)}</TD>
              {f.has_pipeline && <TD className="tabular text-right">{money(w.in_high)}</TD>}
              <TD className="tabular text-right">{money(w.new_business)}</TD>
            </TR>
          ))}
        </TBody>
      </Table>
    </details>
  );
}

/** The forecast as it would have been made some weeks ago, beside what happened. */
function Check() {
  const [weeks, setWeeks] = useState(4);
  const q = useQuery({
    queryKey: ["report-forecast-check", weeks],
    queryFn: () => api.get<ForecastCheck>("/reports/forecast/check", { weeks }),
    placeholderData: keepPreviousData,
  });
  const c = q.data;
  const rows: [string, string, string, string | null][] = c
    ? [
        ["Revenue", c.in_expected, c.actual_in, c.in_low],
      ]
    : [];
  return (
    <Card className="overflow-x-auto">
      <CardHeader className="flex flex-row items-start justify-between gap-4">
        <div>
          <CardTitle>How did the forecast do?</CardTitle>
          <CardDescription>
            {c ? <>The forecast as it would have been made on {formatDate(c.made_on)}, beside what happened up to {formatDate(c.until)}.</> : "The forecast made some weeks ago, beside what happened."}
          </CardDescription>
        </div>
        <Select aria-label="Weeks back" value={weeks} onChange={(e) => setWeeks(Number(e.target.value))} className="w-36">
          {[4, 8, 13].map((w) => <option key={w} value={w}>{w} weeks ago</option>)}
        </Select>
      </CardHeader>
      {q.isError ? <CardContent><ErrorState error={q.error} onRetry={() => q.refetch()} /></CardContent> : !c ? <CardContent><TableSkeleton /></CardContent> : (
        <Table>
          <THead>
            <TR>
              <TH />
              <TH className="text-right">Forecast ({c.base_currency})</TH>
              <TH className="text-right">Actual</TH>
              <TH className="text-right">Difference</TH>
            </TR>
          </THead>
          <TBody>
            {rows.map(([label, expected, actual, low]) => {
              const diff = num(actual) - num(expected);
              return (
                <TR key={label}>
                  <TD className="font-medium">{label}</TD>
                  <TD className="tabular text-right">
                    {money(expected)}
                    {low !== null && <span className="block text-xs text-muted-foreground">low {money(low)}</span>}
                  </TD>
                  <TD className="tabular text-right">{money(actual)}</TD>
                  <TD className="tabular text-right">
                    {diff > 0 ? "+" : ""}{money(diff)}
                    {num(expected) !== 0 && <span className="block text-xs text-muted-foreground">{diff > 0 ? "+" : ""}{Math.round((diff / Math.abs(num(expected))) * 100)}%</span>}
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
        <CardDescription>
          Each customer who paid in the last year, with its rhythm and what it would bring in over the next 13 weeks if it keeps that rhythm. The forecast
          counts only the share of this that usually comes.
        </CardDescription>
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
              <SortTH sort={table.head("expected")} className="text-right" title="If it keeps its rhythm">Next 13 weeks</SortTH>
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
          {!f.has_pipeline && " Until a bid is valued, the high case is the expected one and isn't shown."}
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
