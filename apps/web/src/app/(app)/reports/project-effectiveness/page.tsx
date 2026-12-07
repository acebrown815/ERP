"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { DateRange, useReportRange } from "@/components/accounting/report-controls";
import { num, SERIES, Sparkline, StatTile } from "@/components/charts/charts";
import { ExportMenu } from "@/components/erp/export-menu";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/input";
import { Badge, Card, CardDescription, CardHeader, CardTitle, Label } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatAmount } from "@/lib/money";
import { useCan } from "@/lib/session";
import type { Effectiveness } from "@/lib/types";
import { cn } from "@/lib/utils";

type Row = Effectiveness["rows"][number];
type Verdict = Row["verdict"];

const VERDICT: Record<Verdict, { label: string; variant: "success" | "outline" | "warning" | "destructive" | "muted"; hint: string }> = {
  strong: { label: "Pays well", variant: "success", hint: "Brings in 1.5 times the middle project or more per person-week" },
  fair: { label: "Fair", variant: "outline", hint: "Around the middle project per person-week" },
  weak: { label: "Low return", variant: "warning", hint: "Under half of the middle project per person-week" },
  no_income: { label: "No income", variant: "destructive", hint: "Took time in this range and brought nothing in" },
  too_little: { label: "Too little time", variant: "muted", hint: "Under one person-week: too little to judge" },
  untracked: { label: "No time reported", variant: "muted", hint: "Brought money in, but nobody reported time on it" },
  internal: { label: "Internal", variant: "muted", hint: "No customer: no income expected" },
};
const NEEDS_A_LOOK: Verdict[] = ["no_income", "weak"];

// Where one of their projects stands among everyone's (compare): the share of all projects it earns more than.
function rankLabel(pct: number): string {
  if (pct >= 75) return "top quarter";
  if (pct >= 50) return "above the middle";
  if (pct >= 25) return "below the middle";
  return "bottom quarter";
}

const weeks = (v: string | number) => {
  const n = num(v);
  return n === 0 ? "0" : n < 10 ? n.toFixed(1) : Math.round(n).toString();
};

/** Time from weekly reports against each project's income: which projects pay for the time they take. */
export default function ProjectEffectivenessPage() {
  const weekly = useCan()("work_reports.review", "all");
  const { range, setRange, ready } = useReportRange("last_6");
  const [only, setOnly] = useState<"all" | "attention">("all");
  // Projects nobody reported time on can't be judged, so they're left out unless asked for.
  const [showUntimed, setShowUntimed] = useState(false);
  // An employee: their projects against everyone's, without names (the API leaves out whose and which).
  const [compare, setCompare] = useState(false);
  const q = useQuery({
    queryKey: ["report-project-effectiveness", range, compare],
    queryFn: () => api.get<Effectiveness>("/reports/project-effectiveness", { ...range, ...(compare ? { compare: "true" } : {}) }),
    placeholderData: keepPreviousData,
    enabled: ready,
  });
  const r = q.data;
  const base = r?.base_currency ?? "";
  const all = r?.rows ?? [];
  const untimed = all.filter((x) => num(x.person_weeks) === 0);
  const timed = all.filter((x) => num(x.person_weeks) > 0);
  const attention = timed.filter((x) => NEEDS_A_LOOK.includes(x.verdict));
  const rows = only === "attention" ? attention : showUntimed ? all : timed;
  // An employee sees their own projects: their own time, and the revenue credited to them (as in My Performance).
  const own = r?.scope === "own";
  const incomeLabel = own ? "Credited to you" : "Income";
  const bench = compare && own ? r?.benchmark ?? null : null;
  // Return: best first when sorted biggest first.
  const verdicts = Object.keys(VERDICT);
  const sorted = useSort(rows, {
    name: (x) => x.name,
    verdict: (x) => verdicts.length - verdicts.indexOf(x.verdict),
    time: (x) => x.person_weeks,
    logged: (x) => x.logged_hours,
    income: (x) => x.income,
    per_week: (x) => x.income_per_week,
    rank: (x) => x.rank_pct,
  });

  return (
    <>
      <PageHeader
        title="Project effectiveness"
        description={
          own ? (
            <>
              Your time on each of your projects, from the share of the week you give it in your weekly reports, against the revenue credited to you
              from it. A whole week is one person-week (about {r?.hours_per_week ?? 40} hours); projects without a share split what the others leave.
              Each project is compared with the middle one of your projects.
            </>
          ) : (
            <>
              The time people spend on each project, from the share of the week they give it in their weekly reports, against the money it brings in.
              A person&apos;s whole week is one person-week (about {r?.hours_per_week ?? 40} hours); projects without a share split what the others
              leave. Each project is judged by its income per person-week against the middle project&apos;s.
            </>
          )
        }
        actions={
          <>
            <DateRange {...range} onChange={setRange} />
            <ExportMenu path="/reports/project-effectiveness" params={range} />
          </>
        }
      />
      {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !r ? <TableSkeleton /> : timed.length === 0 && !showUntimed ? (
        <EmptyState
          title="No time reported in this range"
          description={`Time comes from the projects in submitted weekly reports, with their share of the week.${untimed.length ? ` ${untimed.length} project${untimed.length === 1 ? "" : "s"} brought ${own ? "you revenue" : "income in"} without any time reported.` : ""}`}
          action={untimed.length ? <Button variant="outline" size="sm" onClick={() => setShowUntimed(true)}>Show them</Button> : undefined}
        />
      ) : (
        <>
          <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile label="Time reported" value={weeks(r.person_weeks)} unit="person-weeks"
              hint={`About ${formatAmount(num(r.person_weeks) * r.hours_per_week, 0)} hours, from ${r.reports} weekly reports`} />
            <StatTile label={incomeLabel} value={formatAmount(r.income)} unit={base}
              hint={own ? "Revenue credited to you from these projects in the range" : "Received for these projects in the range"} />
            <StatTile label={`${incomeLabel} per person-week`} value={r.income_per_week ? formatAmount(r.income_per_week) : "—"} unit={base}
              hint={r.median_per_week ? `Middle project: ${formatAmount(r.median_per_week)} ${base}` : "No project to compare yet"} />
            <button type="button" aria-pressed={only === "attention"} onClick={() => setOnly(only === "attention" ? "all" : "attention")}
              className={cn("rounded-lg text-left ring-primary focus-visible:outline-none focus-visible:ring-2", only === "attention" && "ring-2")}>
              <StatTile label="Need a look" value={String(attention.length)} tone={attention.length ? "bad" : undefined}
                hint={attention.length ? "Low return or no income; click to show only these" : "Every project pays for its time"} />
            </button>
          </div>

          <Card className="mb-6">
            <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
              <div className="flex flex-col gap-1.5">
                <CardTitle>Where the time goes, and where the money comes from</CardTitle>
                <CardDescription>
                  {own ? "Each project's share of your time, against its share of the revenue credited to you." : "Each project's share of all the time reported, against its share of all the income."}
                </CardDescription>
              </div>
              {own && (
                <div className="flex items-center gap-2 text-sm">
                  <Checkbox id="compare_all" checked={compare} onChange={(e) => setCompare(e.target.checked)} />
                  <Label htmlFor="compare_all" className="font-normal" title="Against everyone's projects in the company, without names">Compare with everyone&apos;s projects</Label>
                </div>
              )}
            </CardHeader>
            <ul className="flex flex-col gap-3 px-6 pb-6">
              {timed.slice(0, 12).map((x) => (
                <li key={x.project_id} className="grid gap-1 sm:grid-cols-[12rem_1fr] sm:items-center sm:gap-4">
                  <span className="truncate text-sm font-medium" title={x.name}>{x.name}</span>
                  <div className="flex flex-col gap-1">
                    <Bar pct={num(x.time_pct)} color={SERIES[0]} label={`Time ${x.time_pct}%`} />
                    <Bar pct={num(x.income_pct)} color={SERIES[1]} label={`Income ${x.income_pct}%`} />
                    {bench && (
                      <span className="text-xs text-muted-foreground">
                        {x.income_per_week ? `${formatAmount(x.income_per_week)} ${base} per person-week` : "Nothing per person-week"}
                        {x.rank_pct != null ? (
                          <> · <span className={cn("font-medium", x.rank_pct >= 50 ? "text-success" : "text-warning")}>{rankLabel(x.rank_pct)}</span>: more than {x.rank_pct}% of everyone&apos;s projects</>
                        ) : (
                          " · not ranked (under a person-week of your time)"
                        )}
                      </span>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </Card>

          {untimed.length > 0 && only === "all" && (
            <div className="mb-3 flex items-center gap-2 text-sm">
              <Checkbox id="show_untimed" checked={showUntimed} onChange={(e) => setShowUntimed(e.target.checked)} />
              <Label htmlFor="show_untimed" className="font-normal">
                Show projects with no time reported ({untimed.length})
              </Label>
              <span className="text-muted-foreground">
                {own ? "They brought you revenue, but you gave them no share of your week, so they can't be judged." : "They brought income in, but nobody gave them a share of their week, so they can't be judged."}
              </span>
            </div>
          )}
          <Card className="overflow-x-auto">
            <Table>
              <THead>
                <TR>
                  <SortTH sort={sorted.head("name")}>Project</SortTH>
                  <SortTH sort={sorted.head("verdict")}>Return</SortTH>
                  <SortTH sort={sorted.head("time")} className="text-right" title="From weekly reports: each person's share of their week">Time</SortTH>
                  <SortTH sort={sorted.head("logged")} className="text-right" title="Hours logged on the project's tasks in this range, for comparison">Hours logged</SortTH>
                  <SortTH sort={sorted.head("income")} className="text-right">{incomeLabel}</SortTH>
                  <SortTH sort={sorted.head("per_week")} className="text-right" title={`${incomeLabel} divided by person-weeks`}>Per person-week</SortTH>
                  {bench && <SortTH sort={sorted.head("rank")} title="Against everyone's projects in the company, without names">Against everyone</SortTH>}
                  {!own && <TH>Who</TH>}
                  <TH title="Per month: time (first) and income">Months</TH>
                </TR>
              </THead>
              <TBody>
                {sorted.rows.map((x) => {
                  const v = VERDICT[x.verdict];
                  return (
                    <TR key={x.project_id}>
                      <TD>
                        <Link href={own ? `/projects/${x.project_id}` : `/projects/${x.project_id}?tab=financials`} className="font-medium hover:underline">{x.name}</Link>
                        <span className="block text-xs text-muted-foreground">{x.customer_name ?? "No customer"}</span>
                      </TD>
                      <TD><Badge variant={v.variant} title={v.hint}>{v.label}</Badge></TD>
                      <TD className="tabular whitespace-nowrap text-right">
                        {weeks(x.person_weeks)} <span className="text-xs text-muted-foreground">pw</span>
                        <span className="block text-xs text-muted-foreground">≈ {formatAmount(x.hours_estimate, 0)} h</span>
                      </TD>
                      <TD className="tabular text-right text-muted-foreground">{num(x.logged_hours) ? formatAmount(x.logged_hours, 1) : "—"}</TD>
                      <TD className="tabular text-right">{formatAmount(x.income)}</TD>
                      <TD className={cn("tabular text-right font-medium", x.verdict === "weak" && "text-warning", x.verdict === "no_income" && "text-destructive")}>
                        {x.income_per_week ? formatAmount(x.income_per_week) : "—"}
                      </TD>
                      {bench && (
                        <TD className="whitespace-nowrap text-sm">
                          {x.rank_pct != null ? <span title={`More than ${x.rank_pct}% of everyone's projects`}>{rankLabel(x.rank_pct)}</span> : <span className="text-muted-foreground">—</span>}
                        </TD>
                      )}
                      {!own && (
                        <TD className="max-w-56 text-sm">
                          {x.people.length ? x.people.map((p, i) => (
                            <span key={p.employee_id}>
                              {i > 0 && ", "}
                              {/* Their weekly reports say what the time went on: for those who review everyone's. */}
                              {weekly ? <Link href={`/weekly-report/people/${p.employee_id}`} className="hover:underline" title="Weekly report progress">{p.name}</Link> : p.name}
                              {` (${weeks(p.person_weeks)})`}
                            </span>
                          )) : <span className="text-muted-foreground">—</span>}
                        </TD>
                      )}
                      <TD>
                        <div className="flex flex-col gap-0.5">
                          <Sparkline values={x.months.map((m) => num(m.person_weeks))} color={SERIES[0]} label={`${x.name}: time per month`} />
                          <Sparkline values={x.months.map((m) => num(m.income))} color={SERIES[1]} label={`${x.name}: income per month`} />
                        </div>
                      </TD>
                    </TR>
                  );
                })}
              </TBody>
            </Table>
          </Card>
          <p className="mt-3 text-xs text-muted-foreground">
            pw = person-weeks.{" "}
            {own ? "Revenue is credited to you when the customer pays" : "Income is what came in for the project in this range"}, so a project paid at
            the end can look weak until then.
          </p>
        </>
      )}
    </>
  );
}

function Bar({ pct, color, label }: { pct: number; color: string; label: string }) {
  return (
    <div className="flex items-center gap-2" role="img" aria-label={label}>
      <div className="h-2.5 flex-1 rounded-full bg-muted">
        <div className="h-2.5 rounded-full" style={{ width: `${Math.min(pct, 100)}%`, background: color }} />
      </div>
      <span className="w-24 shrink-0 text-xs tabular text-muted-foreground">{label}</span>
    </div>
  );
}
