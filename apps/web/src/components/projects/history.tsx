"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowRightLeft, CalendarClock, CircleDollarSign, Diamond, Flag, Play, Plus, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { formatAmount } from "@/lib/money";
import type { ProjectHistory, ProjectHistoryEvent } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

const ICON: Record<ProjectHistoryEvent["kind"], LucideIcon> = {
  created: Plus,
  started: Play,
  status: ArrowRightLeft,
  payment: CircleDollarSign,
  milestone: Diamond,
  deadline: Flag,
  expected_payment: CalendarClock,
};

const TONE: Record<NonNullable<ProjectHistoryEvent["tone"]>, string> = {
  default: "border-border bg-card text-foreground",
  muted: "border-border bg-muted text-muted-foreground",
  success: "border-success/40 bg-success/10 text-success",
  warning: "border-warning/50 bg-warning/15 text-[color-mix(in_oklch,var(--warning),black_35%)] dark:text-warning",
  danger: "border-destructive/40 bg-destructive/10 text-destructive",
};

const PAST_SHOWN = 12;

function Stat({ label, value, hint, className }: { label: string; value: string; hint?: string; className?: string }) {
  return (
    <div className="min-w-0">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className={cn("tabular truncate text-base font-semibold", className)}>{value}</div>
      {hint && <div className="truncate text-xs text-muted-foreground">{hint}</div>}
    </div>
  );
}

function Forecast({ h }: { h: ProjectHistory }) {
  const f = h.forecast;
  if (!f) return h.forecast_note ? <p className="mb-4 text-sm text-muted-foreground">{h.forecast_note}</p> : null;
  const late = f.days_late > 0;
  return (
    <div className="mb-5 grid grid-cols-2 gap-4 rounded-md border bg-muted/30 p-3 sm:grid-cols-4">
      <Stat label="Received" value={`${formatAmount(f.total_base)} ${h.base_currency}`} hint={`${f.payments} payment${f.payments === 1 ? "" : "s"} since ${formatDate(f.first_payment)}`} />
      <Stat label="Last payment" value={formatDate(f.last_payment)} hint={f.usual_gap_days ? `Usually every ${f.usual_gap_days} days` : undefined} />
      <Stat label="Typical payment" value={f.typical_amount ? `${formatAmount(f.typical_amount)} ${h.base_currency}` : "—"} hint="Median of the recent ones" />
      <Stat
        label="Next payment expected"
        value={f.next_expected ? formatDate(f.next_expected) : "—"}
        className={cn(late && "text-destructive")}
        hint={f.next_expected ? (late ? `${f.days_late} days late` : f.confidence === "rough" ? "Rough guess: only two payments" : "From the usual rhythm") : (h.forecast_note ?? undefined)}
      />
    </div>
  );
}

function HistoryItem({ e, today }: { e: ProjectHistoryEvent; today: string }) {
  const Icon = ICON[e.kind];
  const lateExpected = e.kind === "expected_payment" && e.date < today;
  return (
    <li className="relative flex gap-3 pb-4 last:pb-0">
      <span className={cn("z-10 flex size-7 shrink-0 items-center justify-center rounded-full border", TONE[e.tone ?? "default"], e.upcoming && "border-dashed")}>
        <Icon className="size-3.5" aria-hidden />
      </span>
      <div className="min-w-0 flex-1 pt-0.5">
        <div className="flex flex-wrap items-baseline gap-x-2">
          <span className={cn("text-sm font-medium", e.upcoming && !lateExpected && "text-muted-foreground")}>
            {e.href ? <Link href={e.href} className="hover:underline">{e.title}</Link> : e.title}
          </span>
          {e.upcoming && <Badge variant={lateExpected ? "destructive" : "outline"}>{lateExpected ? "overdue" : "upcoming"}</Badge>}
        </div>
        {e.detail && <p className="text-xs text-muted-foreground">{e.detail}</p>}
      </div>
      <time dateTime={e.date} className="tabular shrink-0 pt-0.5 text-xs text-muted-foreground">{formatDate(e.date)}</time>
    </li>
  );
}

/** What happened on the project and what comes next: status changes, payments, milestones, the next payment. */
export function ProjectHistoryView({ projectId }: { projectId: string }) {
  const q = useQuery({ queryKey: ["project-history", projectId], queryFn: () => api.get<ProjectHistory>(`/projects/${projectId}/history`) });
  const [all, setAll] = useState(false);
  const h = q.data;
  const upcoming = h?.events.filter((e) => e.upcoming) ?? [];
  const past = h?.events.filter((e) => !e.upcoming) ?? [];
  const shown = all ? past : past.slice(0, PAST_SHOWN);
  return (
    <Card className="lg:col-span-2">
      <CardHeader>
        <CardTitle>History</CardTitle>
        <CardDescription>
          {h?.money_visible === false ? "Status changes, milestones and dates." : "Status changes, customer payments, milestones and dates, and when the next payment is due."}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !h ? <TableSkeleton rows={4} /> : (
          <>
            {h.money_visible && <Forecast h={h} />}
            <ol className="relative before:absolute before:bottom-3 before:left-3.5 before:top-3 before:w-px before:bg-border">
              {upcoming.map((e, i) => <HistoryItem key={`u${i}`} e={e} today={h.today} />)}
              {upcoming.length > 0 && past.length > 0 && (
                <li className="relative mb-4 flex items-center gap-3" aria-label="Today">
                  <span className="z-10 flex size-7 shrink-0 items-center justify-center"><span className="size-2.5 rounded-full bg-primary" /></span>
                  <span className="text-xs font-medium uppercase tracking-wide text-primary">Today · {formatDate(h.today)}</span>
                  <span className="h-px flex-1 bg-primary/30" />
                </li>
              )}
              {shown.map((e, i) => <HistoryItem key={`p${i}`} e={e} today={h.today} />)}
            </ol>
            {past.length > PAST_SHOWN && (
              <button type="button" className="mt-3 text-sm text-primary hover:underline" onClick={() => setAll(!all)}>
                {all ? "Show fewer" : `Show all ${past.length} events`}
              </button>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
