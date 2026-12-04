"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ChartLine, ChevronLeft, ChevronRight, CircleCheck, HandHelping, Pencil, Send } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/erp/page-header";
import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Select, Textarea } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { RichInline, RichText } from "@/components/ui/rich-text";
import { InlinePlan } from "@/components/weekly/inline-plan";
import {
  OUTCOME,
  type Outcome,
  pct,
  ProjectStatusBadge,
  Rating,
  RatingPicker,
  ShareBar,
  StateBadge,
  TaskChips,
  weekday,
  weekLabel,
} from "@/components/weekly/shared";
import { api, ApiError } from "@/lib/api";
import type { WeeklyDetail, WeeklyPlan } from "@/lib/types";
import { browseQuery, EmployeeSelect } from "@/components/weekly/employee-select";
import { textOf } from "@/lib/rich-text";
import { formatDateTime } from "@/lib/utils";

const OUTCOME_VARIANT = { done: "success", partly: "warning", not_done: "destructive" } as const;

function OutcomeBadge({ p, className }: { p: WeeklyPlan; className?: string }) {
  const outcome = p.outcome as Outcome | null;
  return (
    <Badge variant={outcome ? OUTCOME_VARIANT[outcome] : "outline"} className={className} title={textOf(p.text)}>
      {outcome ? OUTCOME[outcome] : "Not marked"}
    </Badge>
  );
}

/** Last week's plan as written, each item's badge at the end of the line it was read from. */
function MarkedPlan({ html, plans }: { html: string; plans: WeeklyPlan[] }) {
  return (
    <InlinePlan
      html={html}
      plans={plans}
      render={(p) => <OutcomeBadge p={p} className="ml-2 align-middle" />}
      rest={(items) => (
        <div className="flex flex-col gap-2 border-t pt-3">
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Also on the plan</p>
          <Plans plans={items} marked />
        </div>
      )}
    />
  );
}

function Plans({ plans, marked }: { plans: WeeklyPlan[]; marked?: boolean }) {
  if (!plans.length) return <p className="text-sm text-muted-foreground">Nothing listed.</p>;
  return (
    <ul className="flex flex-col gap-2 text-sm">
      {plans.map((p) => (
        <li key={p.id} className="flex items-start justify-between gap-3">
          <RichInline value={p.text} />
          {marked && <OutcomeBadge p={p} className="shrink-0" />}
        </li>
      ))}
    </ul>
  );
}

/** "Blockers / help needed", open until they (the author) mark it resolved; their progress shows which. */
function Blockers({ d }: { d: WeeklyDetail }) {
  const r = d.report;
  const qc = useQueryClient();
  const resolved = !!r.help_resolved_at;
  const mark = useMutation({
    mutationFn: (to: boolean) => api.post(`/work-reports/${r.id}/help`, { resolved: to }),
    onSuccess: (_, to) => {
      qc.invalidateQueries({ queryKey: ["weekly"] });
      toast.success(to ? "Marked resolved. Your manager has been notified." : "Marked open again");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not save"),
  });
  return (
    <Card className={resolved ? undefined : r.need_help ? "border-warning" : undefined}>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
        <CardTitle>Blockers / help needed</CardTitle>
        {resolved ? (
          <Badge variant="success"><CircleCheck className="size-3" aria-hidden /> Resolved</Badge>
        ) : (
          <Badge variant="warning">Open</Badge>
        )}
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <p className="whitespace-pre-wrap text-sm">{r.blockers || "Asked for help, with no details."}</p>
        {resolved && (
          <p className="text-xs text-muted-foreground">
            Resolved{r.help_resolved_by_name ? ` by ${r.help_resolved_by_name}` : ""}, {formatDateTime(r.help_resolved_at!)}
          </p>
        )}
        {d.is_author && (
          <div>
            <Button size="sm" variant={resolved ? "outline" : "default"} disabled={mark.isPending} onClick={() => mark.mutate(!resolved)}>
              {resolved ? "Reopen" : <><CircleCheck aria-hidden /> Mark resolved</>}
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function Review({ d }: { d: WeeklyDetail }) {
  const qc = useQueryClient();
  const [rating, setRating] = useState<number | null>(d.report.manager_rating ?? null);
  const save = useMutation({
    mutationFn: () => api.post(`/work-reports/${d.report.id}/review`, { rating }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["weekly"] });
      toast.success(`Rated ${rating}/5. ${d.report.employee_name} has been notified.`);
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not save"),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Your review</CardTitle>
        <CardDescription>Rate the week. Once rated, the report can no longer be edited.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <RatingPicker id="review_rating" value={rating} onChange={setRating} />
        <Button className="w-fit" disabled={!rating || rating === d.report.manager_rating} loading={save.isPending} onClick={() => save.mutate()}>
          {d.report.manager_rating ? "Change rating" : "Save rating"}
        </Button>
      </CardContent>
    </Card>
  );
}

function Comments({ d }: { d: WeeklyDetail }) {
  const qc = useQueryClient();
  const [body, setBody] = useState("");
  const send = useMutation({
    mutationFn: () => api.post(`/work-reports/${d.report.id}/comments`, { body }),
    onSuccess: () => {
      setBody("");
      qc.invalidateQueries({ queryKey: ["weekly"] });
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not send"),
  });
  return (
    <Card>
      <CardHeader><CardTitle>Comments</CardTitle></CardHeader>
      <CardContent className="flex flex-col gap-4">
        {d.comments.length === 0 ? (
          <p className="text-sm text-muted-foreground">No comments yet.</p>
        ) : (
          <ul className="flex flex-col gap-3">
            {d.comments.map((c) => (
              <li key={c.id} className="rounded-md border bg-muted/30 p-3 text-sm">
                <p className="mb-1 text-xs text-muted-foreground"><span className="font-medium text-foreground">{c.author_name}</span> · {formatDateTime(c.created_at)}</p>
                <p className="whitespace-pre-wrap">{c.body}</p>
              </li>
            ))}
          </ul>
        )}
        <div className="flex flex-col gap-2">
          <Textarea aria-label="Write a comment" rows={3} placeholder={d.is_author ? "Reply to your manager…" : `Write to ${d.report.employee_name}…`} value={body} maxLength={5000} onChange={(e) => setBody(e.target.value)} />
          <Button className="w-fit" disabled={!body.trim()} loading={send.isPending} onClick={() => send.mutate()}><Send /> Send</Button>
        </div>
      </CardContent>
    </Card>
  );
}

/** Switch to another week's report, or (for whoever reviews others) to someone else's. */
function Switcher({ r }: { r: WeeklyDetail["report"] }) {
  const router = useRouter();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const b = useQuery(browseQuery(r.employee_id)).data;
  if (!b) return null;
  const at = b.weeks.findIndex((w) => w.report_id === r.id);
  const older = at >= 0 ? b.weeks[at + 1] : undefined;
  const newer = at > 0 ? b.weeks[at - 1] : undefined;
  const go = (id: string) => router.push(`/weekly-report/${id}`);

  async function person(employeeId: string) {
    setBusy(true);
    try {
      const theirs = await qc.fetchQuery(browseQuery(employeeId));
      // The same week if they have it, else the closest earlier one, else their oldest.
      const pick = theirs.weeks.find((w) => w.week_start <= r.week_start) ?? theirs.weeks[theirs.weeks.length - 1];
      if (pick) go(pick.report_id);
      else toast.error("They have no reports to show");
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Could not load their reports");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mb-4 flex flex-wrap items-center gap-2">
      <EmployeeSelect employeeId={r.employee_id} disabled={busy} onPick={person} />
      <div className="flex items-center gap-1">
        <Button variant="outline" size="icon" aria-label="Previous week" disabled={!older} onClick={() => older && go(older.report_id)}><ChevronLeft /></Button>
        <Select aria-label="Week" className="h-9 w-auto" value={r.id} onChange={(e) => go(e.target.value)}>
          {at < 0 && <option value={r.id}>{weekLabel(r.week_start)}</option>}
          {b.weeks.map((w) => <option key={w.report_id} value={w.report_id}>{weekLabel(w.week_start)}{w.status === "draft" ? " (draft)" : ""}</option>)}
        </Select>
        <Button variant="outline" size="icon" aria-label="Next week" disabled={!newer} onClick={() => newer && go(newer.report_id)}><ChevronRight /></Button>
      </div>
    </div>
  );
}

export default function WeeklyReportDetailPage() {
  const { id } = useParams<{ id: string }>();
  const q = useQuery({ queryKey: ["weekly", "detail", id], queryFn: () => api.get<WeeklyDetail>(`/work-reports/${id}`) });
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data;
  if (!d) return <TableSkeleton />;
  const r = d.report;
  return (
    <>
      <PageHeader
        title={d.is_author ? "My weekly report" : `${r.employee_name}'s weekly report`}
        description={weekLabel(r.week_start)}
        actions={
          <>
            {d.is_author && r.manager_rating === null && (
              <Button variant="outline" asChild><Link href={`/weekly-report?week=${r.week_start}`}><Pencil /> Edit</Link></Button>
            )}
            <Button variant="outline" asChild><Link href={`/weekly-report/people/${r.employee_id}`}><ChartLine /> Progress</Link></Button>
            <Button variant="outline" asChild><Link href={d.is_author ? "/weekly-report" : `/weekly-report/team?week=${r.week_start}`}><ArrowLeft /> Back</Link></Button>
          </>
        }
      />
      <Switcher r={r} />
      <div className="mb-6 flex flex-wrap items-center gap-2 text-sm">
        {r.status === "submitted" ? <StateBadge state={r.late ? "late" : "submitted"} /> : <Badge variant="muted">Draft</Badge>}
        {r.submitted_at && <span className="text-muted-foreground">Submitted {formatDateTime(r.submitted_at)}</span>}
        {r.need_help && <Badge variant="warning"><HandHelping className="size-3" aria-hidden /> Asked for help</Badge>}
        {r.manager_rating && <Badge>Reviewed by {r.reviewed_by_name}: {r.manager_rating}/5</Badge>}
      </div>

      <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
        <div className="flex flex-col gap-6">
          <Card>
            <CardHeader><CardTitle>Projects</CardTitle></CardHeader>
            <CardContent>
              {r.projects.length === 0 ? <p className="text-sm text-muted-foreground">No projects listed.</p> : (
                <ul className="flex flex-col gap-3">
                  {r.projects.map((p) => (
                    <li key={p.project_id} className="flex flex-col gap-1">
                      <span className="flex flex-wrap items-center gap-2">
                        <Link href={`/projects/${p.project_id}`} className="font-medium hover:underline">{p.project_name}</Link>
                        <ProjectStatusBadge status={p.status} />
                        {p.share !== null && p.share !== undefined && <ShareBar share={p.share} />}
                      </span>
                      <TaskChips tasks={p.tasks ?? []} label={`Tasks on ${p.project_name}`} />
                      {p.note && <span className="whitespace-pre-wrap text-sm text-muted-foreground">{p.note}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle>What I did</CardTitle></CardHeader>
            <CardContent>{r.done ? <RichText value={r.done} /> : <p className="text-sm">—</p>}</CardContent>
          </Card>

          {r.previous_plans.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>Last week&apos;s plan</CardTitle>
                <CardDescription>Completed: {pct(r.completion)} (partly done counts half)</CardDescription>
              </CardHeader>
              <CardContent>
                {r.previous_plan_html ? <MarkedPlan html={r.previous_plan_html} plans={r.previous_plans} /> : <Plans plans={r.previous_plans} marked />}
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHeader><CardTitle>Plan for next week</CardTitle></CardHeader>
            {/* As written in the editor; reports saved before that was kept show the plan's lines. */}
            <CardContent>{r.plan_html ? <RichText value={r.plan_html} /> : <Plans plans={r.plans} />}</CardContent>
          </Card>

          {(r.blockers || r.need_help) && <Blockers d={d} />}
        </div>

        <div className="flex flex-col gap-6">
          <Card>
            <CardContent className="grid grid-cols-2 gap-3 pt-5 text-sm">
              <div><p className="text-muted-foreground">Their rating of the week</p><p className="mt-1 text-lg"><Rating value={r.week_rating} /></p></div>
              <div><p className="text-muted-foreground">Manager&apos;s rating</p><p className="mt-1 text-lg"><Rating value={r.manager_rating} /></p></div>
            </CardContent>
          </Card>
          {d.can_review && <Review key={r.version} d={d} />}
          {r.status === "submitted" && <Comments d={d} />}
          {d.daily_notes.length > 0 && (
            <Card>
              <CardHeader><CardTitle>Daily notes</CardTitle></CardHeader>
              <CardContent>
                <ul className="flex flex-col gap-2 text-sm">
                  {d.daily_notes.map((n) => <li key={n.day}><span className="font-medium">{weekday(n.day)}:</span> <span className="whitespace-pre-wrap">{n.text}</span></li>)}
                </ul>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </>
  );
}
