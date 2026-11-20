"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowRight, ChartLine, HandHelping, MessageSquare, Sparkles, UsersRound } from "lucide-react";
import Link from "next/link";

import { StatTile } from "@/components/charts/charts";
import { TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { addDays, Rating, StateBadge, WeekNav, weekLabel } from "@/components/weekly/shared";
import { api } from "@/lib/api";
import type { WeeklyTeam, WeeklyTeamRow } from "@/lib/types";

/** The team view lives at /weekly-report?view=team (the old /weekly-report/team redirects there). */
export const teamHref = (week?: string) => `/weekly-report?view=team${week ? `&week=${week}` : ""}`;

const useTeam = (week?: string) =>
  useQuery({
    queryKey: ["weekly", "team", week ?? "current"],
    queryFn: () => api.get<WeeklyTeam>("/work-reports/team", { week }),
    placeholderData: keepPreviousData,
  });

const sent = (r: WeeklyTeamRow) => r.state === "submitted" || r.state === "late";
const toRate = (r: WeeklyTeamRow) => !!r.report_id && !r.manager_rating;
/** "Blockers / help needed": they ticked "I need help", or wrote something in that field. */
const flagged = (r: WeeklyTeamRow) => r.need_help || !!r.help_note;
/** Open until they mark it resolved (on their report). */
const helpOpen = (r: WeeklyTeamRow) => flagged(r) && !r.help_resolved;
const flagLabel = (r: WeeklyTeamRow) => (r.need_help ? "Asked for help" : "Reported a blocker");

type Attention = { key: string; row: WeeklyTeamRow; week: string; text: string; note?: string | null; tone: "warning" | "destructive" | "default"; href: string; action: string };

/** What a reviewer should act on, this week and last: open help requests, reports to rate, missing reports. */
function attention(current: WeeklyTeam, last: WeeklyTeam | undefined): Attention[] {
  const out: Attention[] = [];
  const add = (t: WeeklyTeam, label: string) => {
    for (const r of t.rows) {
      const open = r.report_id ? `/weekly-report/${r.report_id}` : `/weekly-report/people/${r.employee_id}`;
      const key = `${t.week_start}-${r.employee_id}`;
      if (helpOpen(r)) {
        out.push({ key: `help-${key}`, row: r, week: label, text: sent(r) ? flagLabel(r) : `${flagLabel(r)} (report not submitted yet)`, note: r.help_note, tone: "warning", href: open, action: "Open" });
      }
      if (toRate(r)) out.push({ key: `rate-${key}`, row: r, week: label, text: r.state === "late" ? "Submitted late, waiting for your rating" : "Waiting for your rating", tone: "default", href: open, action: "Rate" });
      if (r.state === "missing") out.push({ key: `missing-${key}`, row: r, week: label, text: "Report missing", tone: "destructive", href: `/weekly-report/people/${r.employee_id}`, action: "Progress" });
    }
  };
  add(current, "This week");
  if (last) add(last, "Last week");
  const order = { warning: 0, default: 1, destructive: 2 };
  return out.sort((a, b) => order[a.tone] - order[b.tone]);
}

/** For reviewers (managers, administrators): the team's reports for a week, and what needs them now. */
export function TeamOverview({ week, onWeek }: { week?: string; onWeek: (week: string) => void }) {
  const now = useTeam(); // this week: the to-do list always looks at this week and last
  const thisWeek = now.data?.this_week;
  const last = useTeam(thisWeek ? addDays(thisWeek, -7) : undefined);
  const chosen = useTeam(week && week !== thisWeek ? week : undefined); // this week: the same query as `now`
  if (now.isError) return <p className="text-sm text-muted-foreground">No one&apos;s weekly reports come to you.</p>;
  const n = now.data;
  const d = chosen.data;
  if (!n || !d) return <TableSkeleton />;
  const count = (states: string[]) => d.rows.filter((r) => states.includes(r.state)).length;
  const helping = d.rows.filter(flagged).length;
  const ticked = d.rows.filter((r) => r.need_help).length;
  const isNow = d.week_start === n.this_week;
  // Until last week loads, `last` holds this week's data (the same query at first, then keepPreviousData): leave it out.
  const lastWeek = last.data && last.data.week_start !== n.week_start ? last.data : undefined;
  const todo = attention(n, lastWeek);
  const waiting = todo.filter((a) => a.action === "Rate").length;

  return (
    <>
      <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile
          label={isNow ? "Submitted this week" : "Submitted"}
          value={`${count(["submitted", "late"])} of ${d.rows.length}`}
          hint={count(["late"]) ? `${count(["late"])} late` : isNow ? `Due ${d.due_text}` : weekLabel(d.week_start)}
        />
        <StatTile
          label={d.deadline_passed ? "Missing" : "Not submitted yet"}
          value={count(["missing", "draft", "not_due"])}
          tone={d.deadline_passed && count(["missing"]) ? "bad" : undefined}
          hint={count(["draft"]) ? `${count(["draft"])} with a draft started` : undefined}
        />
        <StatTile
          label="Blockers / help needed"
          value={helping}
          tone={d.rows.some(helpOpen) ? "bad" : undefined}
          hint={helping ? `${ticked} ticked "I need help"` : isNow ? "This week" : weekLabel(d.week_start)}
        />
        <StatTile label="Waiting for your rating" value={waiting} hint="This week and last" />
      </div>

      <div className="grid items-start gap-6 lg:grid-cols-[1fr_22rem]">
        <div className="flex flex-col gap-6">
          <Card>
            <CardHeader>
              <CardTitle>Needs your attention</CardTitle>
              <CardDescription>Blockers and help requests, reports to rate and missing reports, this week and last. A blocker stays here until they mark it resolved.</CardDescription>
            </CardHeader>
            <CardContent className="p-0">
              {todo.length === 0 ? (
                <p className="border-t px-6 py-8 text-center text-sm text-muted-foreground">Nothing waiting. Everyone&apos;s reports are in hand.</p>
              ) : (
                <ul className="divide-y border-t">
                  {todo.map((a) => (
                    <li key={a.key}>
                      <Link href={a.href} className="group flex flex-wrap items-center gap-x-3 gap-y-1 px-6 py-3 transition-colors hover:bg-muted/50">
                        <span className="min-w-36 font-medium">{a.row.employee_name}</span>
                        <Badge variant={a.tone}>{a.tone === "warning" && <HandHelping className="size-3" aria-hidden />}{a.text}</Badge>
                        <span className="text-xs text-muted-foreground">{a.week}</span>
                        <span className="ml-auto inline-flex items-center gap-1 text-sm font-medium text-primary group-hover:underline">{a.action} <ArrowRight className="size-3.5" aria-hidden /></span>
                        {a.note && <span className="w-full whitespace-pre-wrap text-sm text-muted-foreground">&ldquo;{a.note}&rdquo;</span>}
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
              <div>
                <CardTitle>{isNow ? "Everyone this week" : "Everyone that week"}</CardTitle>
                <CardDescription>Due {d.due_text}</CardDescription>
              </div>
              <WeekNav week={d.week_start} latest={n.this_week} onChange={onWeek} />
            </CardHeader>
            <CardContent className="p-0">
              {d.rows.length === 0 ? (
                <p className="border-t px-6 py-8 text-center text-sm text-muted-foreground">No one reports to you yet.</p>
              ) : (
                <ul className="divide-y border-t">
                  {d.rows.map((r) => (
                    <li key={r.employee_id} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-6 py-3">
                      {r.report_id ? (
                        <Link href={`/weekly-report/${r.report_id}`} className="min-w-36 font-medium hover:underline">{r.employee_name}</Link>
                      ) : (
                        <span className="min-w-36 font-medium">{r.employee_name}</span>
                      )}
                      <StateBadge state={r.state} />
                      {flagged(r) && (
                        <Badge variant={r.help_resolved ? "success" : "warning"} title={r.help_note ?? undefined}>
                          <HandHelping className="size-3" aria-hidden /> {flagLabel(r)}{r.help_resolved && ": resolved"}
                        </Badge>
                      )}
                      {r.blocked > 0 && <Badge variant="destructive">{r.blocked} blocked</Badge>}
                      {sent(r) && r.projects.length > 0 && <span className="max-w-64 truncate text-xs text-muted-foreground">{r.projects.join(", ")}</span>}
                      <span className="ml-auto flex items-center gap-3 text-sm">
                        {sent(r) && (
                          <span className="text-muted-foreground" title="Their rating · yours">
                            <Rating value={r.week_rating} /> · {toRate(r) ? <Badge variant="outline">To rate</Badge> : <Rating value={r.manager_rating} />}
                          </span>
                        )}
                        {r.comments > 0 && <span className="inline-flex items-center gap-1 text-muted-foreground"><MessageSquare className="size-3.5" aria-hidden />{r.comments}</span>}
                        <Button variant="ghost" size="sm" asChild><Link href={`/weekly-report/people/${r.employee_id}`}><ChartLine /> Progress</Link></Button>
                      </span>
                      {r.headline && (
                        <Link href={`/weekly-report/people/${r.employee_id}`} className="flex w-full items-start gap-1.5 text-xs text-muted-foreground hover:text-foreground" title="AI summary of their recent reports: open it on their progress page">
                          <Sparkles className="mt-0.5 size-3 shrink-0 text-primary" aria-hidden />
                          {r.headline}
                        </Link>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>

        <LastWeek last={last.data} onOpen={onWeek} />
      </div>
    </>
  );
}

function LastWeek({ last: l, onOpen }: { last: WeeklyTeam | undefined; onOpen: (week: string) => void }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Last week</CardTitle>
        <CardDescription>{l ? weekLabel(l.week_start) : " "}</CardDescription>
      </CardHeader>
      <CardContent>
        {!l ? <TableSkeleton /> : (
          <>
            <dl className="flex flex-col gap-3 text-sm">
              <Row label="Submitted" value={`${l.rows.filter(sent).length} of ${l.rows.length}`} />
              <Row label="On time" value={l.rows.filter((r) => r.state === "submitted").length} />
              <Row label="Late" value={l.rows.filter((r) => r.state === "late").length} />
              <Row label="Not submitted" value={l.rows.filter((r) => !sent(r)).length} />
              <Row label="Blockers / help needed" value={l.rows.filter(flagged).length} />
              <Row label="Still to rate" value={l.rows.filter(toRate).length} />
            </dl>
            <Button variant="outline" size="sm" className="mt-4 w-full" onClick={() => onOpen(l.week_start)}>Show last week <ArrowRight /></Button>
          </>
        )}
      </CardContent>
    </Card>
  );
}

function Row({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="flex items-center justify-between">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="font-medium tabular">{value}</dd>
    </div>
  );
}

/** On a manager's own report view: the team this week, in one line, with the way in. */
export function TeamStrip() {
  const q = useTeam();
  const d = q.data;
  if (!d || d.rows.length === 0) return null;
  const submitted = d.rows.filter(sent).length;
  const waiting = d.rows.filter(toRate).length;
  const helping = d.rows.filter(helpOpen).length;
  return (
    <Card className="mb-6">
      <CardContent className="flex flex-wrap items-center gap-x-6 gap-y-2 py-4">
        <span className="flex items-center gap-2 font-medium"><UsersRound className="size-4 text-muted-foreground" aria-hidden /> Your team this week</span>
        <span className="text-sm text-muted-foreground"><span className="font-medium text-foreground tabular">{submitted} of {d.rows.length}</span> submitted</span>
        <span className="text-sm text-muted-foreground"><span className="font-medium text-foreground tabular">{waiting}</span> to rate</span>
        {helping > 0 && <Badge variant="warning"><HandHelping className="size-3" aria-hidden /> {helping} with blockers or asking for help</Badge>}
        <Button variant="outline" size="sm" className="ml-auto" asChild><Link href={teamHref()}>See your team <ArrowRight /></Link></Button>
      </CardContent>
    </Card>
  );
}
