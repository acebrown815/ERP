"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { num, type Row, SERIES, type Series, StatTile, TrendChart } from "@/components/charts/charts";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Checkbox, Select } from "@/components/ui/input";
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

/** The last 13 weeks as they went and the next 13 as forecast, in three cases (reporting/forecast.py). */
export default function ForecastPage() {
  const [drawings, setDrawings] = useState(true);
  const q = useQuery({
    queryKey: ["report-forecast", drawings],
    queryFn: () => api.get<Forecast>("/reports/forecast", { drawings }),
    placeholderData: keepPreviousData,
  });
  const f = q.data;
  const base = f?.base_currency ?? "";
  const end = f?.horizons.at(-1);

  return (
    <>
      <PageHeader
        title="Cash Forecast"
        description={
          <>
            The last 13 weeks as they went, and the next 13 as expected. <strong>Low</strong>: only customers paying now, at the share of their usual rhythm
            that past forecasts saw come in. <strong>Expected</strong>: also new business at its usual share of recent income. <strong>High</strong>: also open
            bids at interview or offer.
          </>
        }
        actions={
          <label className="flex items-center gap-2 text-sm">
            <Checkbox checked={drawings} onChange={(e) => setDrawings(e.target.checked)} /> Count owner drawings
          </label>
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
                  : <>In the low case (no new work), cash runs out in the week of <strong>{formatDate(f.first_negative_week_low!)}</strong>.</>}
              </span>
            </div>
          )}
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile label="Cash now" value={money(f.cash_now)} unit={base} hint={`Salary owed now: ${money(f.salary_owed)} ${base}`} />
            <StatTile label="Money in, next 3 months" value={money(end.in_expected)} unit={base}
              hint={`Low ${money(end.in_low)}${f.has_pipeline ? ` · high ${money(end.in_high)}` : ""} · new business ${money(end.new_business)}`} />
            <StatTile label="Money out, next 3 months" value={money(num(end.out) + num(end.drawings))} unit={base}
              hint={`Expenses & salary ${money(end.out)} · owner drawings ${drawings ? money(end.drawings) : "not counted"}`} />
            <StatTile label="Cash in 3 months" value={money(end.cash_expected)} unit={base} tone={num(end.cash_expected) < 0 ? "bad" : undefined}
              hint={`Low ${money(end.cash_low)}${f.has_pipeline ? ` · high ${money(end.cash_high)}` : ""}`} />
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Cash at the end of each week</CardTitle>
              <CardDescription>{base}. Solid: as it went. Dashed: forecast{drawings ? "" : ", owner drawings not counted"}.</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-6">
              <TrendChart label="Cash at the end of each week, the last 13 and the next 13" unit={base} data={cashRows(f)} lines={lines(f, "Cash")} markX={{ x: "Today", label: "Today" }} />
              <div>
                <p className="mb-2 text-sm font-medium">Money in each week</p>
                <TrendChart label="Money in each week, the last 13 and the next 13" unit={base} height={200} data={inRows(f)} lines={lines(f, "In")}
                  markX={{ x: short(f.weeks[0]!.end), label: "Forecast" }} />
              </div>
              <WeekTable f={f} />
              <div className="flex flex-col gap-1 text-xs text-muted-foreground">
                <p>Money in: {f.new_business_basis}</p>
                <p>Money out: {f.out_basis}{drawings ? "" : " Owner drawings are left out of the forecast."}</p>
              </div>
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

function lines(f: Forecast, what: "Cash" | "In"): Series[] {
  const out: Series[] = [
    { key: "actual", label: "As it went", color: SERIES[0] },
    { key: "expected", label: "Expected", color: SERIES[1], dashed: true },
    { key: "low", label: "Low (no new work)", color: SERIES[2], dashed: true },
  ];
  if (f.has_pipeline) out.push({ key: "high", label: what === "Cash" ? "High (open bids won)" : "High", color: SERIES[3], dashed: true });
  return out;
}

/** Past weeks, then today (where the lines meet), then the forecast weeks. */
function cashRows(f: Forecast): Row[] {
  const now = num(f.cash_now);
  return [
    ...f.history.map((w) => ({ label: short(w.end), actual: num(w.cash), expected: null, low: null, high: null })),
    { label: "Today", actual: now, expected: now, low: now, high: f.has_pipeline ? now : null },
    ...f.weeks.map((w) => ({ label: short(w.end), actual: null, expected: num(w.cash_expected), low: num(w.cash_low), high: f.has_pipeline ? num(w.cash_high) : null })),
  ];
}

function inRows(f: Forecast): Row[] {
  return [
    ...f.history.map((w) => ({ label: short(w.end), actual: num(w.money_in), expected: null, low: null, high: null })),
    ...f.weeks.map((w) => ({ label: short(w.end), actual: null, expected: num(w.in_expected), low: num(w.in_low), high: f.has_pipeline ? num(w.in_high) : null })),
  ];
}

function WeekTable({ f }: { f: Forecast }) {
  const cases = f.has_pipeline ? "low / expected / high" : "low / expected";
  const three = (low: string, expected: string, high: string) => (f.has_pipeline ? `${money(low)} / ${money(expected)} / ${money(high)}` : `${money(low)} / ${money(expected)}`);
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-muted-foreground">Week by week as a table</summary>
      <Table className="mt-2">
        <THead>
          <TR>
            <TH>Week of</TH>
            <TH className="text-right">In</TH>
            <TH className="text-right">Out</TH>
            <TH className="text-right">Owner drawings</TH>
            <TH className="text-right">Cash at the end</TH>
          </TR>
        </THead>
        <TBody>
          <TR><TD colSpan={5} className="bg-muted/40 text-xs font-medium text-muted-foreground">As it went</TD></TR>
          {f.history.map((w) => (
            <TR key={w.start}>
              <TD className="whitespace-nowrap">{formatDate(w.start)}</TD>
              <TD className="tabular text-right">{money(w.money_in)}</TD>
              <TD className="tabular text-right">{money(w.out)}</TD>
              <TD className="tabular text-right">{num(w.drawings) ? money(w.drawings) : "—"}</TD>
              <TD className={cn("tabular text-right", num(w.cash) < 0 && "text-destructive")}>{money(w.cash)}</TD>
            </TR>
          ))}
          <TR><TD colSpan={5} className="bg-muted/40 text-xs font-medium text-muted-foreground">Forecast ({cases})</TD></TR>
          {f.weeks.map((w) => (
            <TR key={w.start}>
              <TD className="whitespace-nowrap">{formatDate(w.start)}</TD>
              <TD className="tabular text-right">{three(w.in_low, w.in_expected, w.in_high)}</TD>
              <TD className="tabular text-right">{money(w.out)}</TD>
              <TD className="tabular text-right">{num(w.drawings) ? money(w.drawings) : "—"}</TD>
              <TD className={cn("tabular text-right", num(w.cash_expected) < 0 && "text-destructive")}>{three(w.cash_low, w.cash_expected, w.cash_high)}</TD>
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
        ["Money in", c.in_expected, c.actual_in, c.in_low],
        ["Expenses & salary", c.out, c.actual_out, null],
        ["Owner drawings", c.drawings, c.actual_drawings, null],
        ["Cash at the end", c.cash_expected, c.actual_cash, c.cash_low],
      ]
    : [];
  return (
    <Card className="overflow-x-auto">
      <CardHeader className="flex flex-row items-start justify-between gap-4">
        <div>
          <CardTitle>How did the forecast do?</CardTitle>
          <CardDescription>
            {c ? <>The forecast as it would have been made on {formatDate(c.made_on)} (owner drawings counted), beside what happened up to {formatDate(c.until)}.</> : "The forecast made some weeks ago, beside what happened."}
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
