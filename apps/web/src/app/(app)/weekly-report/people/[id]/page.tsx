"use client";

import { useQuery } from "@tanstack/react-query";
import { Activity, ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";

import { Delta, SERIES, StatTile, TrendChart } from "@/components/charts/charts";
import { PageHeader } from "@/components/erp/page-header";
import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { HelpBadge, pct, Rating, ShareBar, shortWeek, STATE, StateBadge } from "@/components/weekly/shared";
import { api } from "@/lib/api";
import { EmployeeSelect } from "@/components/weekly/employee-select";
import { InsightCard } from "@/components/weekly/insight-card";
import { useCan } from "@/lib/session";
import type { WeeklyMine, WeeklyTrend } from "@/lib/types";
import { cn } from "@/lib/utils";

const SPANS = [8, 12, 26, 52] as const;

export default function WeeklyProgressPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [weeks, setWeeks] = useState<(typeof SPANS)[number]>(12);
  const q = useQuery({ queryKey: ["weekly", "trend", id, weeks], queryFn: () => api.get<WeeklyTrend>(`/work-reports/people/${id}/trend`, { weeks }) });
  // Whether this is their own page ("your" or "their" in the summary): the weekly report they write names them.
  const mine = useQuery({ retry: false, queryKey: ["weekly", "mine", "current"], queryFn: () => api.get<WeeklyMine>("/work-reports/mine") });
  const can = useCan();
  const own = mine.data?.employee_id === id;
  // Weeks from before weekly reports were used aren't shown at all; the table is newest first.
  const allWeeks = q.data?.weeks ?? [];
  const firstUsed = allWeeks.findIndex((w) => w.state !== "before");
  const table = useSort(firstUsed < 0 ? [] : allWeeks.slice(firstUsed).reverse(), {
    week: (w) => w.week_start,
    state: (w) => STATE[w.state as keyof typeof STATE]?.label ?? w.state,
    done: (w) => w.completion,
    self: (w) => w.week_rating,
    manager: (w) => w.manager_rating,
  });
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const t = q.data;
  if (!t) return <TableSkeleton />;
  const n = (v: string | null | undefined) => (v === null || v === undefined ? null : Number(v));
  // Weeks from before weekly reports were used aren't shown at all.
  const first = t.weeks.findIndex((w) => w.state !== "before");
  const shown = first < 0 ? [] : t.weeks.slice(first);
  const chart = shown.map((w) => ({
    label: shortWeek(w.week_start),
    completion: w.completion === null || w.completion === undefined ? null : Math.round(Number(w.completion) * 100),
    self: w.week_rating ?? null,
    manager: w.manager_rating ?? null,
  }));
  const recent = n(t.completion_recent);
  const before = n(t.completion_before);
  return (
    <>
      <PageHeader
        title={`${t.employee_name}: progress`}
        description="From their weekly reports: whether they report on time, how much of their plan gets done, ratings, and where their time goes."
        actions={
          <>
            {/* Their own page: the money side of the same weeks (reports/me links back here). */}
            {own && can("reports.my_performance") && <Button variant="outline" asChild><Link href="/reports/me"><Activity /> My performance</Link></Button>}
            <Button variant="outline" asChild><Link href="/weekly-report"><ArrowLeft /> Weekly report</Link></Button>
          </>
        }
      />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <EmployeeSelect employeeId={id} onPick={(e) => router.push(`/weekly-report/people/${e}`)} />
        <div role="tablist" aria-label="Period" className="flex w-fit gap-1 rounded-lg border bg-card p-1">
          {SPANS.map((s) => (
            <button key={s} role="tab" aria-selected={weeks === s} onClick={() => setWeeks(s)}
              className={cn("rounded-md px-3 py-1 text-sm", weeks === s ? "bg-primary text-primary-foreground" : "hover:bg-muted")}>
              {s} weeks
            </button>
          ))}
        </div>
      </div>
      <InsightCard employeeId={id} own={own} />
      <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatTile label="On time" value={pct(t.on_time_rate)} hint={`Submitted at all: ${pct(t.submitted_rate)}`} tone={n(t.on_time_rate) !== null && n(t.on_time_rate)! < 0.5 ? "bad" : undefined} />
        <StatTile label="Plan done (last 4 weeks)" value={pct(t.completion_recent)}
          delta={recent !== null && before !== null ? <Delta current={recent} previous={before} suffix="vs the 4 before" /> : undefined} />
        <StatTile label="Their rating of the week" value={t.week_rating_avg ? `${Number(t.week_rating_avg).toFixed(1)}/5` : "—"} hint="Average" />
        <StatTile label="Manager's rating" value={t.manager_rating_avg ? `${Number(t.manager_rating_avg).toFixed(1)}/5` : "—"} hint="Average" />
      </div>
      <div className="mb-6 grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Plan done each week</CardTitle><CardDescription>Share of the week&apos;s plan marked done (partly counts half).</CardDescription></CardHeader>
          <CardContent><TrendChart label="Plan completion by week" data={chart} lines={[{ key: "completion", label: "Plan done", color: SERIES[0] }]} unit="%" height={200} yDomain={[0, 100]} /></CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>Ratings</CardTitle><CardDescription>Their own view of the week, and their manager&apos;s.</CardDescription></CardHeader>
          <CardContent>
            <TrendChart label="Ratings by week" data={chart} height={200} yDomain={[0, 5]}
              lines={[{ key: "self", label: "Their rating", color: SERIES[1] }, { key: "manager", label: "Manager", color: SERIES[2] }]} />
          </CardContent>
        </Card>
      </div>
      <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
        <Card>
          <CardHeader><CardTitle>Week by week</CardTitle></CardHeader>
          <CardContent className="overflow-x-auto p-0">
            <Table>
              <THead>
                <TR>
                  <SortTH sort={table.head("week")}>Week</SortTH>
                  <SortTH sort={table.head("state")}>Report</SortTH>
                  <SortTH sort={table.head("done")} className="text-right">Plan done</SortTH>
                  <SortTH sort={table.head("self")} className="text-right">Their rating</SortTH>
                  <SortTH sort={table.head("manager")} className="text-right">Manager</SortTH>
                  <TH>Flags</TH>
                </TR>
              </THead>
              <TBody>
                {shown.length === 0 && (
                  <TR><TD colSpan={6} className="text-center text-muted-foreground">No weekly reports yet.</TD></TR>
                )}
                {table.rows.map((w) => (
                  <TR key={w.week_start}>
                    <TD>{w.report_id ? <Link href={`/weekly-report/${w.report_id}`} className="font-medium hover:underline">{shortWeek(w.week_start)}</Link> : shortWeek(w.week_start)}</TD>
                    <TD><StateBadge state={w.state} /></TD>
                    <TD className="text-right tabular">{pct(w.completion)}</TD>
                    <TD className="text-right"><Rating value={w.week_rating} /></TD>
                    <TD className="text-right"><Rating value={w.manager_rating} /></TD>
                    <TD>
                      <span className="flex flex-wrap gap-1">
                        <HelpBadge w={w} />
                        {w.blocked.map((b) => <Badge key={b} variant="destructive">Blocked: {b}</Badge>)}
                      </span>
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>Where the time went</CardTitle><CardDescription>Average share of the week, over the weeks a share was given.</CardDescription></CardHeader>
          <CardContent>
            {t.time_shares.length === 0 ? <p className="text-sm text-muted-foreground">No shares of time reported yet.</p> : (
              <ul className="flex flex-col gap-3 text-sm">
                {t.time_shares.map((s) => (
                  <li key={s.project_id} className="flex items-center justify-between gap-3">
                    <Link href={`/projects/${s.project_id}`} className="truncate hover:underline">{s.project_name}</Link>
                    <ShareBar share={Math.round(Number(s.share))} />
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      </div>
    </>
  );
}
