"use client";

import { ChevronLeft, ChevronRight, HandHelping } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

export const PROJECT_STATUS = {
  on_track: { label: "On track", variant: "success" },
  at_risk: { label: "At risk", variant: "warning" },
  blocked: { label: "Blocked", variant: "destructive" },
} as const;
export type ProjectStatus = keyof typeof PROJECT_STATUS;

export const OUTCOME = { done: "Done", partly: "Partly", not_done: "Not done" } as const;
export type Outcome = keyof typeof OUTCOME;

/** A week's report from the reviewer's side: on time, late, still a draft, missing, or not due yet. */
export const STATE = {
  submitted: { label: "On time", variant: "success" },
  late: { label: "Late", variant: "warning" },
  draft: { label: "Not submitted yet", variant: "muted" },
  missing: { label: "Missing", variant: "destructive" },
  not_due: { label: "Not due yet", variant: "outline" },
} as const;

export function StateBadge({ state }: { state: string }) {
  const s = STATE[state as keyof typeof STATE] ?? { label: state, variant: "muted" as const };
  return <Badge variant={s.variant} className="whitespace-nowrap">{s.label}</Badge>;
}

export function ProjectStatusBadge({ status }: { status: string }) {
  const s = PROJECT_STATUS[status as ProjectStatus] ?? { label: status, variant: "muted" as const };
  return <Badge variant={s.variant} className="whitespace-nowrap">{s.label}</Badge>;
}

const day = (iso: string) => new Date(`${iso}T00:00:00Z`);
const fmt = (d: Date, opts: Intl.DateTimeFormatOptions) => d.toLocaleDateString(undefined, { timeZone: "UTC", ...opts });

export const TASK_STATUS: Record<string, string> = { backlog: "Backlog", todo: "To do", in_progress: "In progress", review: "Review", done: "Done" };

/** The project's tasks picked on a report, each with its state now. */
export function TaskChips({ tasks, label }: { tasks: { id: string; number: string; title: string; status: string }[]; label: string }) {
  if (tasks.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label={label}>
      {tasks.map((t) => (
        <li key={t.id}>
          <Badge variant="outline" className="gap-1 font-normal text-foreground">
            <span className="text-muted-foreground tabular">{t.number}</span> {t.title}
            <span className="text-muted-foreground">· {TASK_STATUS[t.status] ?? t.status}</span>
          </Badge>
        </li>
      ))}
    </ul>
  );
}

export function addDays(iso: string, n: number): string {
  const d = day(iso);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

/** "Nov 9 – 15, 2026", in the reader's own date style. */
export function weekLabel(monday: string): string {
  return new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).formatRange(day(monday), day(addDays(monday, 6)));
}

export function shortWeek(monday: string): string {
  return fmt(day(monday), { day: "numeric", month: "short" });
}

export function weekday(iso: string): string {
  return fmt(day(iso), { weekday: "short", day: "numeric", month: "short" });
}

export function pct(v: string | number | null | undefined): string {
  return v === null || v === undefined ? "—" : `${Math.round(Number(v) * 100)}%`;
}

export function WeekNav({ week, latest, onChange }: { week: string; latest: string; onChange: (week: string) => void }) {
  return (
    <div className="flex items-center gap-1">
      <Button variant="outline" size="icon" aria-label="Previous week" onClick={() => onChange(addDays(week, -7))}><ChevronLeft /></Button>
      <span className="min-w-40 px-2 text-center text-sm font-medium tabular">{weekLabel(week)}</span>
      <Button variant="outline" size="icon" aria-label="Next week" disabled={week >= latest} onClick={() => onChange(addDays(week, 7))}><ChevronRight /></Button>
      {week !== latest && <Button variant="ghost" size="sm" onClick={() => onChange(latest)}>This week</Button>}
    </div>
  );
}

const RATING_HINT = ["", "Poor", "Below par", "OK", "Good", "Excellent"];

export function RatingPicker({ id, value, onChange, disabled }: { id: string; value: number | null; onChange: (v: number) => void; disabled?: boolean }) {
  return (
    <div id={id} role="radiogroup" className="flex flex-wrap items-center gap-1.5">
      {[1, 2, 3, 4, 5].map((n) => (
        <button
          key={n}
          type="button"
          role="radio"
          aria-checked={value === n}
          aria-label={`${n} – ${RATING_HINT[n]}`}
          disabled={disabled}
          onClick={() => onChange(n)}
          className={cn(
            "flex size-9 items-center justify-center rounded-md border text-sm font-medium transition-colors disabled:opacity-50",
            value === n ? "border-primary bg-primary text-primary-foreground" : "bg-card hover:bg-accent",
          )}
        >
          {n}
        </button>
      ))}
      <span className="ml-1 text-sm text-muted-foreground">{value ? RATING_HINT[value] : "Not rated"}</span>
    </div>
  );
}

export function Rating({ value }: { value: number | null | undefined }) {
  return value ? <span className="tabular font-medium">{value}/5</span> : <span className="text-muted-foreground">—</span>;
}

/** A thin horizontal bar for a share of time (0–100). */
export function ShareBar({ share }: { share: number }) {
  return (
    <span className="inline-flex items-center gap-2">
      <span className="h-1.5 w-20 overflow-hidden rounded-full bg-muted" aria-hidden>
        <span className="block h-full rounded-full bg-primary" style={{ width: `${Math.min(100, share)}%` }} />
      </span>
      <span className="tabular text-xs text-muted-foreground">{share}%</span>
    </span>
  );
}

/** A week's blockers / help request, open or resolved by their reviewer; nothing when none was raised. */
export function HelpBadge({ w }: { w: { need_help: boolean; blockers?: boolean; help_resolved?: boolean } }) {
  if (!w.need_help && !w.blockers) return null;
  const label = w.need_help ? "Asked for help" : "Blocker";
  return (
    <Badge variant={w.help_resolved ? "success" : "warning"} title={w.help_resolved ? "Marked resolved" : "Not resolved yet"}>
      <HandHelping className="size-3" aria-hidden /> {label}: {w.help_resolved ? "resolved" : "open"}
    </Badge>
  );
}
