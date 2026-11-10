"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChartLine, HandHelping, MessageSquare, Plus, Send, Trash2, UsersRound } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { toast } from "sonner";

import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Checkbox, Input, Select, Textarea } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import {
  OUTCOME,
  type Outcome,
  PROJECT_STATUS,
  type ProjectStatus,
  pct,
  Rating,
  RatingPicker,
  shortWeek,
  StateBadge,
  WeekNav,
  weekday,
} from "@/components/weekly/shared";
import { api, ApiError } from "@/lib/api";
import { useCan } from "@/lib/session";
import type { WeeklyHistoryRow, WeeklyMine } from "@/lib/types";
import { cn, formatDateTime } from "@/lib/utils";

type ProjectLine = { project_id: string; status: ProjectStatus; share: string; note: string };
type PlanLine = { id: string | null; text: string };

function toastError(err: unknown) {
  toast.error(err instanceof ApiError ? [err.message, ...err.errors.map((e) => e.message)].join(" · ") : "Could not save");
}

function ReportForm({ data, week }: { data: WeeklyMine; week: string }) {
  const qc = useQueryClient();
  const r = data.report;
  const [projects, setProjects] = useState<ProjectLine[]>(
    r?.projects.map((p) => ({ project_id: p.project_id, status: p.status as ProjectStatus, share: p.share?.toString() ?? "", note: p.note ?? "" })) ?? [],
  );
  const [done, setDone] = useState(r?.done ?? "");
  const [plans, setPlans] = useState<PlanLine[]>(r?.plans.length ? r.plans.map((p) => ({ id: p.id, text: p.text })) : [{ id: null, text: "" }]);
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
        projects: projects.map((p) => ({ project_id: p.project_id, status: p.status, share: p.share === "" ? null : Number(p.share), note: p.note || null })),
        done,
        plans: plans.filter((p) => p.text.trim()),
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

  return (
    <div className="flex flex-col gap-6">
      {data.previous_plans.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>How did last week&apos;s plan go?</CardTitle>
            <CardDescription>Mark each thing you planned. This is how progress is measured over time.</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="flex flex-col gap-3">
              {data.previous_plans.map((p) => (
                <li key={p.id} className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                  <span className="text-sm">{p.text}</span>
                  <div role="radiogroup" aria-label={`Outcome: ${p.text}`} className="flex shrink-0 gap-1">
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
                  </div>
                </li>
              ))}
            </ul>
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
              <Input aria-label={`Note on ${nameOf(p.project_id)}`} placeholder="A short note (optional)" className="sm:col-span-4" value={p.note} maxLength={500} disabled={locked} onChange={(e) => setProject(i, { note: e.target.value })} />
            </div>
          ))}
          {errors.projects && <p role="alert" className="text-xs text-destructive">{errors.projects}</p>}
          <div className="flex flex-wrap items-center justify-between gap-2">
            {free.length > 0 && !locked ? (
              <Select aria-label="Add a project" className="w-auto" value="" onChange={(e) => e.target.value && setProjects((rows) => [...rows, { project_id: e.target.value, status: "on_track", share: "", note: "" }])}>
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
          <FormField id="w_done" label="What I did this week" required error={errors.done} hint="In your own words: what you finished, what moved forward, anything worth knowing.">
            <Textarea id="w_done" rows={6} value={done} disabled={locked} onChange={(e) => setDone(e.target.value)} />
          </FormField>

          <div className="flex flex-col gap-1.5">
            <p className="text-sm font-medium">Plan for next week</p>
            <p className="text-xs text-muted-foreground">One item per line. Next week you&apos;ll mark each one as done, partly done or not done.</p>
            {plans.map((p, i) => (
              <div key={i} className="flex gap-2">
                <Input aria-label={`Plan item ${i + 1}`} value={p.text} maxLength={500} disabled={locked}
                  onChange={(e) => setPlans((rows) => rows.map((row, j) => (j === i ? { ...row, text: e.target.value } : row)))} />
                <Button variant="ghost" size="icon" aria-label={`Remove plan item ${i + 1}`} disabled={locked || plans.length === 1} onClick={() => setPlans((rows) => rows.filter((_, j) => j !== i))}><Trash2 /></Button>
              </div>
            ))}
            {!locked && plans.length < 15 && (
              <Button variant="outline" size="sm" className="w-fit" onClick={() => setPlans((rows) => [...rows, { id: null, text: "" }])}><Plus /> Add item</Button>
            )}
            {errors.plans && <p role="alert" className="text-xs text-destructive">{errors.plans}</p>}
          </div>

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

function History() {
  const q = useQuery({ queryKey: ["weekly", "history"], queryFn: () => api.get<WeeklyHistoryRow[]>("/work-reports/mine/history") });
  if (!q.data?.length) return null;
  return (
    <Card>
      <CardHeader><CardTitle>Earlier reports</CardTitle></CardHeader>
      <CardContent className="overflow-x-auto p-0">
        <Table>
          <THead>
            <TR><TH>Week</TH><TH>Status</TH><TH className="text-right">Plan done</TH><TH className="text-right">My rating</TH><TH className="text-right">Manager</TH><TH className="text-right">Comments</TH></TR>
          </THead>
          <TBody>
            {q.data.map((h) => (
              <TR key={h.id}>
                <TD><Link href={`/weekly-report/${h.id}`} className="font-medium hover:underline">Week of {shortWeek(h.week_start)}</Link></TD>
                <TD>{h.status === "draft" ? <Badge variant="muted">Draft</Badge> : <StateBadge state={h.late ? "late" : "submitted"} />}</TD>
                <TD className="text-right tabular">{pct(h.completion)}</TD>
                <TD className="text-right"><Rating value={h.week_rating} /></TD>
                <TD className="text-right"><Rating value={h.manager_rating} /></TD>
                <TD className="text-right tabular">{h.comments || "—"}</TD>
              </TR>
            ))}
          </TBody>
        </Table>
      </CardContent>
    </Card>
  );
}

function WeeklyReport() {
  const params = useSearchParams();
  const router = useRouter();
  const can = useCan();
  const week = params.get("week") ?? undefined;
  const q = useQuery({ retry: false, queryKey: ["weekly", "mine", week ?? "current"], queryFn: () => api.get<WeeklyMine>("/work-reports/mine", { week }) });
  if (q.isError) {
    if (q.error instanceof ApiError && (q.error.status === 404 || q.error.status === 403)) {
      return (
        <>
          <PageHeader title="Weekly report" />
          <EmptyState
            title="No weekly report for you"
            description={q.error.status === 404 ? "Your sign-in isn't linked to an employee record, so you don't write weekly reports." : q.error.message}
            action={can("work_reports.review", "all") ? <Button asChild><Link href="/weekly-report/team"><UsersRound /> Team reports</Link></Button> : undefined}
          />
        </>
      );
    }
    return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  }
  const d = q.data;
  if (!d) return <TableSkeleton />;
  const r = d.report;
  const due = new Date(d.due_at);
  const overdue = !r?.submitted_at && due < new Date();
  return (
    <>
      <PageHeader
        title="Weekly report"
        description={<>Due {d.due_text}. You can change it until your manager reviews it.</>}
        actions={
          <>
            {d.reviews_others && <Button variant="outline" asChild><Link href="/weekly-report/team"><UsersRound /> Team reports</Link></Button>}
            <Button variant="outline" asChild><Link href={`/weekly-report/people/${d.employee_id}`}><ChartLine /> My progress</Link></Button>
          </>
        }
      />
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <WeekNav week={d.week_start} latest={d.this_week} onChange={(w) => router.replace(w === d.this_week ? "/weekly-report" : `/weekly-report?week=${w}`)} />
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
      <div className="mt-6"><History /></div>
    </>
  );
}

export default function WeeklyReportPage() {
  return (
    <Suspense fallback={<TableSkeleton />}>
      <WeeklyReport />
    </Suspense>
  );
}
