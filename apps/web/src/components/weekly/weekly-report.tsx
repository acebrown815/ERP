"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  ArrowRight,
  CalendarClock,
  ChartLine,
  CircleCheck,
  HandHelping,
  MessageSquare,
  Pencil,
  Plus,
  Rocket,
  Send,
  Trash2,
  UserRound,
  UsersRound,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { toast } from "sonner";

import { Delta, StatTile } from "@/components/charts/charts";
import { FormField } from "@/components/erp/form-field";
import { MultiSelect } from "@/components/erp/multi-select";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Checkbox, Input, Select, Textarea } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { RichInline, RichTextEditor } from "@/components/ui/rich-text";
import { CompanyProgressView } from "@/components/weekly/company-progress";
import { InlinePlan, taskOnly } from "@/components/weekly/inline-plan";
import { TeamOverview, teamHref, TeamStrip } from "@/components/weekly/team-overview";
import {
  addDays,
  HelpBadge,
  OUTCOME,
  type Outcome,
  PROJECT_STATUS,
  type ProjectStatus,
  pct,
  Rating,
  RatingPicker,
  ShareBar,
  StateBadge,
  TASK_STATUS,
  TaskChips,
  WeekNav,
  weekday,
  weekLabel,
} from "@/components/weekly/shared";
import { api, ApiError } from "@/lib/api";
import { itemsToList, listToItems, textOf } from "@/lib/rich-text";
import { useCan } from "@/lib/session";
import type { TaskPick, WeeklyHistoryRow, WeeklyMine, WeeklyTrend } from "@/lib/types";
import { matchPlans } from "@/lib/weekly-plans";
import { cn, formatDateTime } from "@/lib/utils";

type ProjectLine = { project_id: string; status: ProjectStatus; share: string; note: string; tasks: TaskPick[] };

function toastError(err: unknown) {
  toast.error(err instanceof ApiError ? [err.message, ...err.errors.map((e) => e.message)].join(" · ") : "Could not save");
}

/** Last week's blockers / help request, still open: theirs to mark resolved once it is (their manager is told). */
function OpenBlocker({ report }: { report: NonNullable<WeeklyMine["previous_help"]> }) {
  const qc = useQueryClient();
  const resolve = useMutation({
    mutationFn: () => api.post(`/work-reports/${report.id}/help`, { resolved: true }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["weekly"] });
      toast.success("Marked resolved. Your manager has been notified.");
    },
    onError: toastError,
  });
  return (
    <Card className="border-warning">
      <CardHeader>
        <CardTitle className="flex items-center gap-2"><HandHelping className="size-4" aria-hidden /> Last week&apos;s blocker</CardTitle>
        <CardDescription>Still open. Mark it resolved once it is, so your progress shows it.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <p className="whitespace-pre-wrap text-sm">{report.blockers || "You asked for help, with no details."}</p>
        <Button size="sm" className="shrink-0" disabled={resolve.isPending} onClick={() => resolve.mutate()}>
          <CircleCheck aria-hidden /> Mark resolved
        </Button>
      </CardContent>
    </Card>
  );
}

/** The project's tasks worked on this week (optional): picked from its open tasks and those done lately, yours first. */
function ProjectTasks({ projectId, projectName, week, value, disabled, onChange }: {
  projectId: string;
  projectName: string;
  week: string;
  value: TaskPick[];
  disabled: boolean;
  onChange: (v: TaskPick[]) => void;
}) {
  const q = useQuery({
    queryKey: ["weekly", "task-choices", projectId, week],
    queryFn: () => api.get<TaskPick[]>("/work-reports/mine/tasks", { project_id: projectId, week_start: week }),
    enabled: !disabled,
    retry: false,
  });
  // Those already picked stay listed even when no longer offered (done long ago, or the project closed).
  const all = [...(q.data ?? []), ...value.filter((v) => !q.data?.some((c) => c.id === v.id))];
  const byId = new Map(all.map((t) => [t.id, t]));
  return (
    <div className="flex flex-col gap-2 sm:col-span-4">
      {!disabled && (
        <div className="flex flex-wrap items-center gap-2">
          <MultiSelect
            className="w-full sm:w-72"
            ariaLabel={`Tasks on ${projectName}`}
            placeholder={q.isLoading ? "Loading tasks…" : all.length ? "Tasks worked on (optional)" : "No tasks on this project"}
            noun="tasks"
            options={all.map((t) => ({ value: t.id, label: t.title, hint: `${t.number} · ${TASK_STATUS[t.status] ?? t.status}${t.mine ? " · yours" : ""}` }))}
            value={value.map((t) => t.id)}
            onChange={(ids) => onChange(ids.map((id) => byId.get(id)).filter((t): t is TaskPick => !!t))}
          />
        </div>
      )}
      <TaskChips tasks={value} label={`Tasks picked on ${projectName}`} />
    </div>
  );
}

function ReportForm({ data, week }: { data: WeeklyMine; week: string }) {
  const qc = useQueryClient();
  const r = data.report;
  const [projects, setProjects] = useState<ProjectLine[]>(
    r?.projects.map((p) => ({ project_id: p.project_id, status: p.status as ProjectStatus, share: p.share?.toString() ?? "", note: p.note ?? "", tasks: p.tasks ?? [] })) ?? [],
  );
  const [done, setDone] = useState(r?.done ?? "");
  // The plan is a bulleted list in a rich-text editor; each item is still saved on its own, and marked next week.
  // Reopened as it was typed; reports saved before that was kept show their items one per line.
  const [planHtml, setPlanHtml] = useState(() => r?.plan_html || itemsToList(r?.plans.map((p) => p.text) ?? []));
  const [planLines, setPlanLines] = useState<string[]>(r?.plans.map((p) => p.text) ?? []);
  const [blockers, setBlockers] = useState(r?.blockers ?? "");
  const [needHelp, setNeedHelp] = useState(r?.need_help ?? false);
  const [rating, setRating] = useState<number | null>(r?.week_rating ?? null);
  const [outcomes, setOutcomes] = useState<Record<string, Outcome | null>>(
    Object.fromEntries(data.previous_plans.map((p) => [p.id, (p.outcome as Outcome | null) ?? null])),
  );
  const [errors, setErrors] = useState<Record<string, string>>({});
  const locked = !data.can_edit;
  const submitted = r?.status === "submitted";

  const save = useMutation({
    mutationFn: (submit: boolean) =>
      api.put(`/work-reports/mine/${week}`, {
        version: r?.version ?? null,
        projects: projects.map((p) => ({ project_id: p.project_id, status: p.status, share: p.share === "" ? null : Number(p.share), note: p.note || null, task_ids: p.tasks.map((t) => t.id) })),
        done,
        plans: matchPlans(planLines, r?.plans ?? []),
        plan_html: planHtml,
        blockers,
        need_help: needHelp,
        week_rating: rating,
        previous_outcomes: Object.entries(outcomes).map(([plan_id, outcome]) => ({ plan_id, outcome })),
        submit,
      }),
    onSuccess: (_, submit) => {
      setErrors({});
      qc.invalidateQueries({ queryKey: ["weekly"] });
      toast.success(submit && !submitted ? "Report submitted. Your manager has been notified." : "Saved");
    },
    onError: (err) => {
      if (err instanceof ApiError) setErrors(err.fieldErrors());
      toastError(err);
    },
  });

  const used = new Set(projects.map((p) => p.project_id));
  const free = data.project_options.filter((o) => !used.has(o.id));
  const total = projects.reduce((sum, p) => sum + (Number(p.share) || 0), 0);
  const setProject = (i: number, patch: Partial<ProjectLine>) => setProjects((rows) => rows.map((row, j) => (j === i ? { ...row, ...patch } : row)));
  const nameOf = (id: string) => data.project_options.find((o) => o.id === id)?.name ?? r?.projects.find((p) => p.project_id === id)?.project_name ?? "?";

  const picker = (p: WeeklyMine["previous_plans"][number]) => (
    <span role="radiogroup" aria-label={`Outcome: ${textOf(p.text)}`} className="inline-flex shrink-0 gap-1">
      {(Object.keys(OUTCOME) as Outcome[]).map((o) => (
        <button
          key={o}
          type="button"
          role="radio"
          aria-checked={outcomes[p.id] === o}
          disabled={locked}
          onClick={() => setOutcomes((cur) => ({ ...cur, [p.id]: cur[p.id] === o ? null : o }))}
          className={cn(
            "rounded-md border px-2.5 py-1 text-xs font-medium transition-colors",
            outcomes[p.id] === o
              ? o === "done" ? "border-success bg-success/15 text-success" : o === "partly" ? "border-warning bg-warning/20" : "border-destructive bg-destructive/10 text-destructive"
              : "bg-card hover:bg-muted",
          )}
        >
          {OUTCOME[o]}
        </button>
      ))}
    </span>
  );
  const planList = (items: WeeklyMine["previous_plans"]) => (
    <ul className="flex flex-col gap-3">
      {items.map((p) => (
        <li key={p.id} className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <RichInline value={p.text} />
          {picker(p)}
        </li>
      ))}
    </ul>
  );

  return (
    <div className="flex flex-col gap-6">
      {data.previous_help && <OpenBlocker report={data.previous_help} />}
      {data.previous_plans.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>How did last week&apos;s plan go?</CardTitle>
            <CardDescription>Mark each thing you planned. This is how progress is measured over time.</CardDescription>
          </CardHeader>
          <CardContent>
            {data.previous_plan_html ? (
              // The plan as written, each item's buttons on the line it was read from; a line with several items
              // names each one.
              <InlinePlan
                html={data.previous_plan_html}
                plans={data.previous_plans}
                render={(p, shared) =>
                  shared ? (
                    <span className="mt-1.5 flex flex-wrap items-center gap-2 pl-4 font-normal">
                      <span className="text-muted-foreground">{taskOnly(textOf(p.text))}</span>
                      {picker(p)}
                    </span>
                  ) : (
                    <span className="ml-2 inline-flex align-middle">{picker(p)}</span>
                  )
                }
                rest={(items) => (
                  <div className="flex flex-col gap-3 border-t pt-3">
                    <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Also on the plan</p>
                    {planList(items)}
                  </div>
                )}
              />
            ) : (
              planList(data.previous_plans)
            )}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Projects this week</CardTitle>
          <CardDescription>Where your time went, roughly. Leave the share empty if you&apos;re not sure.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          {projects.length === 0 && <p className="text-sm text-muted-foreground">No projects added yet.</p>}
          {projects.map((p, i) => (
            <div key={p.project_id} className="grid gap-2 rounded-md border p-3 sm:grid-cols-[1fr_9rem_6rem_auto] sm:items-end">
              <div>
                <p className="text-xs text-muted-foreground">Project</p>
                <p className="font-medium">{nameOf(p.project_id)}</p>
              </div>
              <FormField id={`wp_status_${i}`} label="Status">
                <Select id={`wp_status_${i}`} value={p.status} disabled={locked} onChange={(e) => setProject(i, { status: e.target.value as ProjectStatus })}>
                  {(Object.keys(PROJECT_STATUS) as ProjectStatus[]).map((s) => <option key={s} value={s}>{PROJECT_STATUS[s].label}</option>)}
                </Select>
              </FormField>
              <FormField id={`wp_share_${i}`} label="Time %">
                <Input id={`wp_share_${i}`} type="number" min={0} max={100} inputMode="numeric" value={p.share} disabled={locked} onChange={(e) => setProject(i, { share: e.target.value })} />
              </FormField>
              <Button variant="ghost" size="icon" aria-label={`Remove ${nameOf(p.project_id)}`} disabled={locked} onClick={() => setProjects((rows) => rows.filter((_, j) => j !== i))}><Trash2 /></Button>
              <ProjectTasks projectId={p.project_id} projectName={nameOf(p.project_id)} week={week} value={p.tasks} disabled={locked} onChange={(tasks) => setProject(i, { tasks })} />
              <Textarea aria-label={`Note on ${nameOf(p.project_id)}`} placeholder="A short note (optional)" rows={2} className="sm:col-span-4" value={p.note} maxLength={500} disabled={locked} onChange={(e) => setProject(i, { note: e.target.value })} />
            </div>
          ))}
          {errors.projects && <p role="alert" className="text-xs text-destructive">{errors.projects}</p>}
          <div className="flex flex-wrap items-center justify-between gap-2">
            {free.length > 0 && !locked ? (
              <Select aria-label="Add a project" className="w-auto" value="" onChange={(e) => e.target.value && setProjects((rows) => [...rows, { project_id: e.target.value, status: "on_track", share: "", note: "", tasks: [] }])}>
                <option value="">+ Add a project…</option>
                {free.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
              </Select>
            ) : <span />}
            {projects.length > 0 && <span className={cn("text-sm tabular", total > 100 ? "text-destructive" : "text-muted-foreground")}>Total {total}%</span>}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="flex flex-col gap-5 pt-5">
          <FormField id="w_done" label="What I did this week" required error={errors.done} hint="In your own words: what you finished, what moved forward, anything worth knowing. Use the toolbar for bold, lists and links.">
            <RichTextEditor id="w_done" label="What I did this week" value={done} disabled={locked} aria-invalid={!!errors.done} onChange={setDone} />
          </FormField>

          <FormField
            id="w_plans"
            label="Plan for next week"
            error={errors.plans}
            hint="One item per line or bullet. Next week you'll mark each one as done, partly done or not done."
          >
            <RichTextEditor id="w_plans" label="Plan for next week" value={planHtml} disabled={locked} aria-invalid={!!errors.plans} onChange={(html) => { setPlanHtml(html); setPlanLines(listToItems(html)); }} />
          </FormField>

          <FormField id="w_blockers" label="Blockers / help needed" hint="Anything slowing you down.">
            <Textarea id="w_blockers" rows={3} value={blockers} disabled={locked} onChange={(e) => setBlockers(e.target.value)} />
          </FormField>
          <label htmlFor="w_help" className={cn("flex items-start gap-2 rounded-md border p-3 text-sm", needHelp && "border-warning bg-warning/10")}>
            <Checkbox id="w_help" checked={needHelp} disabled={locked} onChange={(e) => setNeedHelp(e.target.checked)} />
            <span>
              <span className="flex items-center gap-1.5 font-medium"><HandHelping className="size-4" aria-hidden /> I need help</span>
              <span className="text-muted-foreground">Your manager is notified as soon as you save.</span>
            </span>
          </label>

          <FormField id="w_rating" label="How did the week go?">
            <RatingPicker id="w_rating" value={rating} onChange={setRating} disabled={locked} />
          </FormField>
        </CardContent>
      </Card>

      {!locked && (
        <div className="flex flex-wrap justify-end gap-2">
          {!submitted && <Button variant="outline" loading={save.isPending && !save.variables} onClick={() => save.mutate(false)}>Save draft</Button>}
          <Button loading={save.isPending && !!save.variables} onClick={() => save.mutate(true)}>
            <Send /> {submitted ? "Save changes" : "Submit report"}
          </Button>
        </div>
      )}
    </div>
  );
}

function DailyNotes({ data, week }: { data: WeeklyMine; week: string }) {
  const qc = useQueryClient();
  const today = new Date().toLocaleDateString("en-CA");
  const inWeek = week === data.this_week;
  const existing = data.daily_notes.find((n) => n.day === today)?.text ?? "";
  const [text, setText] = useState(existing);
  const save = useMutation({
    mutationFn: () => api.put(`/work-reports/daily/${today}`, { text }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["weekly", "mine"] });
      toast.success("Note saved");
    },
    onError: toastError,
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Daily notes</CardTitle>
        <CardDescription>Optional: a line a day makes the weekly report quick to write.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {inWeek && (
          <div className="flex flex-col gap-2">
            <Textarea aria-label="Today's note" rows={2} placeholder="What did you do today?" value={text} maxLength={1000} onChange={(e) => setText(e.target.value)} />
            <Button size="sm" variant="outline" className="w-fit" disabled={text === existing} loading={save.isPending} onClick={() => save.mutate()}>Save today&apos;s note</Button>
          </div>
        )}
        {data.daily_notes.length === 0 ? (
          !inWeek && <p className="text-sm text-muted-foreground">No notes that week.</p>
        ) : (
          <ul className="flex flex-col gap-2 text-sm">
            {data.daily_notes.map((n) => (
              <li key={n.day}><span className="font-medium">{weekday(n.day)}:</span> <span className="whitespace-pre-wrap">{n.text}</span></li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}


/** What a week needs from its author, and where to go for it. */
function weekAction(w: { week_start: string; state: string; report_id?: string | null }): { label: string; href: string } {
  if (w.report_id && (w.state === "submitted" || w.state === "late")) return { label: "Open", href: `/weekly-report/${w.report_id}` };
  if (w.state === "draft") return { label: "Continue draft", href: `/weekly-report?week=${w.week_start}` };
  return { label: "Write it", href: `/weekly-report?week=${w.week_start}` };
}

function CompletionBar({ value }: { value: string | null | undefined }) {
  if (value === null || value === undefined) return <span className="text-xs text-muted-foreground">Plan not marked</span>;
  const p = Math.round(Number(value) * 100);
  return (
    <span className="inline-flex items-center gap-2" title="Share of the week's plan marked done (partly counts half)">
      <span className="h-1.5 w-20 overflow-hidden rounded-full bg-muted" aria-hidden>
        <span className={cn("block h-full rounded-full", p >= 75 ? "bg-success" : p >= 40 ? "bg-warning" : "bg-destructive")} style={{ width: `${p}%` }} />
      </span>
      <span className="tabular text-xs text-muted-foreground">{p}% done</span>
    </span>
  );
}

const WEEK_STATE: Record<string, string> = {
  submitted: "submitted",
  late: "submitted late",
  draft: "draft",
  missing: "missing",
  not_due: "not written",
  before: "not written",
};

/** Write (or open) the report for an earlier week: the last 12, with where each one stands. */
function OtherWeek({ thisWeek, states }: { thisWeek: string; states: Map<string, string> }) {
  const router = useRouter();
  const weeks = Array.from({ length: 12 }, (_, i) => addDays(thisWeek, -7 * (i + 1)));
  return (
    <Select
      aria-label="Write another week"
      className="w-auto min-w-56"
      value=""
      onChange={(e) => e.target.value && router.push(`/weekly-report?week=${e.target.value}`)}
    >
      <option value="">+ Write another week…</option>
      {weeks.map((w) => (
        <option key={w} value={w}>{weekLabel(w)} · {WEEK_STATE[states.get(w) ?? "before"] ?? "not written"}</option>
      ))}
    </Select>
  );
}

/** This week: its state, the deadline, a summary once written, and the one thing to do next. */
function ThisWeek({ d }: { d: WeeklyMine }) {
  const r = d.report;
  const overdue = !r?.submitted_at && new Date(d.due_at) < new Date();
  const reviewed = !!r?.manager_rating;
  const state = !r
    ? overdue ? "Overdue" : "Not started"
    : r.status === "draft" ? (overdue ? "Overdue · draft" : "Draft") : reviewed ? "Reviewed" : r.late ? "Submitted late" : "Submitted";
  const tone = state.startsWith("Overdue") ? "destructive" : reviewed || state === "Submitted" ? "success" : r?.late ? "warning" : "muted";
  const cta = !r ? "Write this week's report" : r.status === "draft" ? "Continue draft" : d.can_edit ? "Edit report" : "View report";
  const href = reviewed && r ? `/weekly-report/${r.id}` : `/weekly-report?week=${d.this_week}`;
  const toMark = d.previous_plans.filter((p) => !p.outcome).length;
  return (
    <Card className="mb-6 overflow-hidden border-primary/25 bg-gradient-to-br from-primary/[0.06] via-card to-card">
      <CardContent className="flex flex-col gap-5 p-5 sm:p-6 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex min-w-0 flex-col gap-2">
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">This week</p>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-xl font-semibold">{weekLabel(d.this_week)}</h2>
            <Badge variant={tone}>{state}</Badge>
          </div>
          <p className="flex items-center gap-1.5 text-sm text-muted-foreground">
            <CalendarClock className="size-4" aria-hidden />
            {r?.submitted_at ? <>Submitted {formatDateTime(r.submitted_at)}</> : <>Due {d.due_text}</>}
          </p>
          {toMark > 0 && !r?.submitted_at && (
            <p className="text-sm text-muted-foreground">
              Last week&apos;s plan has {toMark} item{toMark === 1 ? "" : "s"} to mark as done, partly done or not done.
            </p>
          )}
        </div>
        {r && (
          <dl className="grid grid-cols-2 gap-x-8 gap-y-3 text-sm sm:grid-cols-4 lg:grid-cols-2 xl:grid-cols-4">
            <div><dt className="text-xs text-muted-foreground">Plan items</dt><dd className="font-medium tabular">{r.plans.length || "—"}</dd></div>
            <div><dt className="text-xs text-muted-foreground">Projects</dt><dd className="font-medium tabular">{r.projects.length || "—"}</dd></div>
            <div><dt className="text-xs text-muted-foreground">Your rating</dt><dd><Rating value={r.week_rating} /></dd></div>
            <div><dt className="text-xs text-muted-foreground">Manager</dt><dd><Rating value={r.manager_rating} /></dd></div>
          </dl>
        )}
        <div className="flex shrink-0 flex-wrap gap-2">
          <Button asChild size="lg"><Link href={href}>{r ? <Pencil /> : <Plus />} {cta}</Link></Button>
          {r?.status === "submitted" && !reviewed && (
            <Button asChild variant="outline" size="lg"><Link href={`/weekly-report/${r.id}`}><MessageSquare /> Comments</Link></Button>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

/** The landing page: this week, the headline numbers, and the weeks before, each one click from its report. */
function Overview({ d }: { d: WeeklyMine }) {
  const trend = useQuery({
    queryKey: ["weekly", "trend", d.employee_id, 12],
    queryFn: () => api.get<WeeklyTrend>(`/work-reports/people/${d.employee_id}/trend`, { weeks: 12 }),
  });
  const history = useQuery({ queryKey: ["weekly", "history"], queryFn: () => api.get<WeeklyHistoryRow[]>("/work-reports/mine/history") });
  const t = trend.data;
  const comments = new Map((history.data ?? []).map((h) => [h.id, h.comments]));
  // Earlier weeks, newest first; weeks from before weekly reports were used aren't shown.
  const weeks = (t?.weeks ?? []).filter((w) => w.state !== "before" && w.week_start < d.this_week).reverse();
  const n = (v: string | null | undefined) => (v === null || v === undefined ? null : Number(v));
  const recent = n(t?.completion_recent);
  const before = n(t?.completion_before);
  const avg = (v: string | null | undefined) => (v ? `${Number(v).toFixed(1)}/5` : "—");

  return (
    <>
      <ThisWeek d={d} />
      {d.reviews_others && <TeamStrip />}
      <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile
          label="On time"
          value={t ? pct(t.on_time_rate) : undefined}
          hint={t ? `Submitted at all: ${pct(t.submitted_rate)} · last 12 weeks` : undefined}
          tone={n(t?.on_time_rate) !== null && n(t?.on_time_rate)! < 0.5 ? "bad" : undefined}
        />
        <StatTile
          label="Plan done"
          value={t ? pct(t.completion_recent) : undefined}
          hint="Last 4 weeks"
          delta={recent !== null && before !== null ? <Delta current={recent} previous={before} suffix="vs the 4 before" /> : undefined}
        />
        <StatTile label="Your rating of your weeks" value={t ? avg(t.week_rating_avg) : undefined} hint="Average" />
        <StatTile label="Manager's rating" value={t ? avg(t.manager_rating_avg) : undefined} hint="Average" />
      </div>
      <div className="grid items-start gap-6 lg:grid-cols-[1fr_20rem]">
        <Card>
          <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
            <div>
              <CardTitle>Recent weeks</CardTitle>
              <CardDescription>Open a week to see the report, your manager&apos;s rating and comments.</CardDescription>
            </div>
            <OtherWeek thisWeek={d.this_week} states={new Map((t?.weeks ?? []).map((w) => [w.week_start, w.state]))} />
          </CardHeader>
          <CardContent className="p-0">
            {!t ? (
              <div className="p-5"><TableSkeleton /></div>
            ) : weeks.length === 0 ? (
              <p className="border-t px-6 py-8 text-center text-sm text-muted-foreground">Your earlier weeks will appear here, one row per week.</p>
            ) : (
              <ol className="divide-y border-t">
                {weeks.map((w) => {
                  const a = weekAction(w);
                  const c = w.report_id ? comments.get(w.report_id) ?? 0 : 0;
                  const sent = !!w.report_id && (w.state === "submitted" || w.state === "late"); // a draft has no figures yet
                  return (
                    <li key={w.week_start}>
                      <Link href={a.href} className="group flex flex-col gap-2 px-6 py-3.5 transition-colors hover:bg-muted/50 sm:flex-row sm:items-center sm:gap-4">
                        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1">
                          <span className="w-36 shrink-0 text-sm font-medium tabular">{weekLabel(w.week_start)}</span>
                          <StateBadge state={w.state} />
                          {sent && <CompletionBar value={w.completion} />}
                          <HelpBadge w={w} />
                        </div>
                        <div className="flex items-center gap-4 text-sm">
                          {sent && (
                            <>
                              <span className="text-muted-foreground" title="Your rating · your manager's">
                                <Rating value={w.week_rating} /> · <Rating value={w.manager_rating} />
                              </span>
                              {c > 0 && (
                                <span className="inline-flex items-center gap-1 text-muted-foreground"><MessageSquare className="size-3.5" aria-hidden />{c}</span>
                              )}
                            </>
                          )}
                          <span className="inline-flex items-center gap-1 font-medium text-primary group-hover:underline">{a.label} <ArrowRight className="size-3.5" aria-hidden /></span>
                        </div>
                      </Link>
                    </li>
                  );
                })}
              </ol>
            )}
          </CardContent>
        </Card>
        <div className="flex flex-col gap-6">
          <DailyNotes key={d.week_start} data={d} week={d.week_start} />
          {t && t.time_shares.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>Where your time went</CardTitle>
                <CardDescription>Average share of the week, last 12 weeks.</CardDescription>
              </CardHeader>
              <CardContent>
                <ul className="flex flex-col gap-3 text-sm">
                  {t.time_shares.map((s) => (
                    <li key={s.project_id} className="flex items-center justify-between gap-3">
                      <Link href={`/projects/${s.project_id}`} className="truncate hover:underline">{s.project_name}</Link>
                      <ShareBar share={Math.round(Number(s.share))} />
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </>
  );
}

/** One week's report, to write or change. */
function WeekEditor({ d }: { d: WeeklyMine }) {
  const router = useRouter();
  const r = d.report;
  const overdue = !r?.submitted_at && new Date(d.due_at) < new Date();
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <WeekNav week={d.week_start} latest={d.this_week} onChange={(w) => router.replace(`/weekly-report?week=${w}`)} />
        <div className="flex flex-wrap items-center gap-2 text-sm">
          {!r || r.status === "draft" ? (
            <Badge variant={overdue ? "destructive" : "muted"}>{overdue ? "Overdue" : r ? "Draft" : "Not started"}</Badge>
          ) : (
            <>
              <StateBadge state={r.late ? "late" : "submitted"} />
              <span className="text-muted-foreground">Submitted {formatDateTime(r.submitted_at)}</span>
            </>
          )}
          {r?.manager_rating && <Badge variant="default">Reviewed by {r.reviewed_by_name}: {r.manager_rating}/5</Badge>}
          {r?.status === "submitted" && (
            <Button variant="ghost" size="sm" asChild><Link href={`/weekly-report/${r.id}`}><MessageSquare /> Comments</Link></Button>
          )}
        </div>
      </div>
      {!d.can_edit && (
        <p className="mb-4 rounded-md border bg-muted/40 p-3 text-sm text-muted-foreground">This report has been reviewed, so it can no longer be changed. You can still reply in the comments.</p>
      )}
      <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
        <ReportForm key={`${d.week_start}-${r?.version ?? 0}`} data={d} week={d.week_start} />
        <div className="flex flex-col gap-6">
          <DailyNotes key={d.week_start} data={d} week={d.week_start} />
        </div>
      </div>
    </>
  );
}


export type View = "mine" | "team" | "company" | "group";

type Views = { mine: boolean; team: boolean; company: boolean };

/** "My report | My team | Company" (or "Group"): My report for those who write reports, My team for those who review
 * others', and the progress view for every employee (work_reports/company.py): the company's for those who review
 * everyone's, their group's for everyone else ("Group", at /weekly-report/group). Not shown when there's only one. */
function ViewTabs({ view, views, staff }: { view: View; views: Views; staff: boolean }) {
  if (Object.values(views).filter(Boolean).length < 2) return null;
  const tab = (active: boolean) =>
    cn("inline-flex items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium transition-colors", active ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground");
  const progress = view === "company" || view === "group";
  return (
    <nav aria-label="Weekly report views" className="mb-6 flex w-fit gap-1 rounded-lg border bg-card p-1">
      {views.mine && <Link href="/weekly-report" aria-current={view === "mine" ? "page" : undefined} className={tab(view === "mine")}><UserRound className="size-4" aria-hidden /> My report</Link>}
      {views.team && <Link href={teamHref()} aria-current={view === "team" ? "page" : undefined} className={tab(view === "team")}><UsersRound className="size-4" aria-hidden /> My team</Link>}
      {views.company && (
        <Link href={progressHref(staff)} aria-current={progress ? "page" : undefined} className={tab(progress)}>
          <Rocket className="size-4" aria-hidden /> {staff ? "Group" : "Company"}
        </Link>
      )}
    </nav>
  );
}

const progressHref = (staff: boolean) => (staff ? "/weekly-report/group" : "/weekly-report/company");

const COMPANY_TITLE = "Company progress";
const COMPANY_TEXT = "Everyone's weekly reports, counted and read by AI: is the company moving forward, what stalled, and who needs attention.";
const GROUP_TITLE = "Group progress";
const GROUP_TEXT = "How your group is doing, from its weekly reports: what moved forward, what stalled, who needs attention, and where the time and the income go.";

function CompanyView({ staff, views }: { staff: boolean; views: Views }) {
  return (
    <>
      <PageHeader title={staff ? GROUP_TITLE : COMPANY_TITLE} description={staff ? GROUP_TEXT : COMPANY_TEXT} />
      <ViewTabs view={staff ? "group" : "company"} views={views} staff={staff} />
      <CompanyProgressView staff={staff} />
    </>
  );
}

function TeamView({ week }: { week?: string }) {
  const router = useRouter();
  return <TeamOverview week={week} onWeek={(w) => router.replace(teamHref(w))} />;
}

const TEAM_TITLE = "Weekly reports";
const TEAM_TEXT = "Your team's weekly reports: who has reported, who asked for help, and what is waiting for your rating.";

function WeeklyReport({ view: asked }: { view: View }) {
  const params = useSearchParams();
  const can = useCan();
  // /weekly-report: your own; without a week the overview, with one (?week=, a Monday) that week's report, to write
  // or change. /weekly-report/team: the team's reports (?week= for another week). /weekly-report/company: everyone's,
  // for those who review everyone's; /weekly-report/group: their group's, for every other employee. Each is sent to
  // their own of the two.
  const everyone = can("work_reports.review", "all");
  const router = useRouter();
  const progress = asked === "company" || asked === "group";
  const mine = everyone ? "company" : "group";
  useEffect(() => {
    if (progress && asked !== mine) router.replace(`/weekly-report/${mine}${window.location.search}`);
  }, [progress, asked, mine, router]);
  const view: View = progress ? "company" : asked;
  const team = view === "team";
  const week = params.get("week") ?? undefined;
  const own = view === "mine" ? week : undefined;
  const q = useQuery({ retry: false, queryKey: ["weekly", "mine", own ?? "current"], queryFn: () => api.get<WeeklyMine>("/work-reports/mine", { week: own }) });
  if (q.isError) {
    if (q.error instanceof ApiError && (q.error.status === 404 || q.error.status === 403)) {
      // No reports of their own (an administrator without an employee record, or someone whose role doesn't write
      // them but who has people reporting to them): the team's reports are the page.
      // A 403: they have an employee record, they just don't write reports; so their group's progress may be theirs
      // too (the page says so when they're in no group).
      const reviews = can("work_reports.review") || q.error.code === "reviews_only";
      const views = { mine: false, team: reviews, company: everyone || q.error.status === 403 };
      if (view === "company" && views.company) return <CompanyView staff={!everyone} views={views} />;
      if (reviews) {
        return (
          <>
            <PageHeader title={TEAM_TITLE} description={TEAM_TEXT} />
            <ViewTabs view="team" views={views} staff={!everyone} />
            <TeamView week={team ? week : undefined} />
          </>
        );
      }
      return (
        <>
          <PageHeader title="Weekly report" />
          <EmptyState
            title="No weekly report for you"
            description={q.error.status === 404 ? "Your sign-in isn't linked to an employee record, so you don't write weekly reports." : q.error.message}
            action={views.company && <Button variant="outline" asChild><Link href={progressHref(!everyone)}><Rocket /> {everyone ? "See the company's progress" : "See your group's progress"}</Link></Button>}
          />
        </>
      );
    }
    return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  }
  const d = q.data;
  if (!d) return <TableSkeleton />;
  // Their group's progress: none for an employee in no group (and managing none).
  const views = { mine: true, team: d.reviews_others, company: everyone || d.in_group };
  if (view === "company") {
    return views.company ? <CompanyView staff={!everyone} views={views} /> : (
      <>
        <PageHeader title={GROUP_TITLE} />
        <EmptyState title="No group progress for you" description="You aren't in a group, so there's no group progress to show." />
      </>
    );
  }
  if (team && d.reviews_others) {
    return (
      <>
        <PageHeader title={TEAM_TITLE} description={TEAM_TEXT} />
        <ViewTabs view="team" views={views} staff={!everyone} />
        <TeamView week={week} />
      </>
    );
  }
  return (
    <>
      <PageHeader
        title={own ? `Weekly report · ${weekLabel(d.week_start)}` : "Weekly report"}
        description={
          own ? <>Due {d.due_text}. You can change it until your manager reviews it.</> : "Your weeks at a glance: this week's report, how your plans are going, and every week before."
        }
        actions={
          <>
            {own && <Button variant="outline" asChild><Link href="/weekly-report"><ArrowLeft /> All weeks</Link></Button>}
            <Button variant="outline" asChild><Link href={`/weekly-report/people/${d.employee_id}`}><ChartLine /> My progress</Link></Button>
          </>
        }
      />
      {!own && <ViewTabs view="mine" views={views} staff={!everyone} />}
      {own ? <WeekEditor d={d} /> : <Overview d={d} />}
    </>
  );
}

/** The weekly report's views, each at its own address (app/(app)/weekly-report: page, team/, company/, group/). */
export function WeeklyReportView({ view }: { view: View }) {
  return (
    <Suspense fallback={<TableSkeleton />}>
      <WeeklyReport view={view} />
    </Suspense>
  );
}
