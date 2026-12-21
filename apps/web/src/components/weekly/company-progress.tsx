"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowDownRight, ArrowUpRight, CircleSlash, Lightbulb, Minus, RefreshCw, Sparkles, Timer, TrendingUp, UserRoundSearch } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { Delta, SERIES, StatTile, TrendChart } from "@/components/charts/charts";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle, Skeleton } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, THead, TR } from "@/components/ui/table";
import { pct, shortWeek, weekLabel } from "@/components/weekly/shared";
import { api, ApiError } from "@/lib/api";
import { formatAmount, formatMoney } from "@/lib/money";
import { useDepartments } from "@/lib/queries";
import { useCan } from "@/lib/session";
import type { CompanyProgress } from "@/lib/types";
import { cn, formatDateTime } from "@/lib/utils";

const PERIODS = [4, 8, 12] as const;
type Analysis = NonNullable<CompanyProgress["analysis"]>;

const n = (v: string | number | null | undefined) => (v === null || v === undefined ? null : Number(v));

/** A change against the period before: in points for rates, in plain numbers for counts. */
function Change({ now, before, points, goodWhenUp = true, weeks }: { now: number | null; before: number | null; points?: boolean; goodWhenUp?: boolean; weeks: number }) {
  if (now === null || before === null) return null;
  const diff = points ? Math.round((now - before) * 100) : now - before;
  const good = diff === 0 ? null : diff > 0 === goodWhenUp;
  const Icon = diff === 0 ? Minus : diff > 0 ? ArrowUpRight : ArrowDownRight;
  return (
    <span className={cn("inline-flex items-center gap-0.5 text-xs", good === true && "text-success", good === false && "text-destructive", good === null && "text-muted-foreground")}>
      <Icon className="size-3.5" aria-hidden />
      <span className="tabular">{diff === 0 ? "No change" : `${diff > 0 ? "+" : ""}${diff}${points ? " pts" : ""}`}</span>
      <span className="text-muted-foreground">vs the {weeks} weeks before</span>
    </span>
  );
}

function Section({ icon: Icon, title, children, className }: { icon: typeof Sparkles; title: string; children: React.ReactNode; className?: string }) {
  return (
    <section className={className}>
      <h3 className="mb-2 flex items-center gap-1.5 text-sm font-semibold"><Icon className="size-4 text-primary" aria-hidden /> {title}</h3>
      {children}
    </section>
  );
}

function Areas({ items, none }: { items: { area: string; note: string }[]; none: string }) {
  if (!items.length) return <p className="text-sm text-muted-foreground">{none}</p>;
  return (
    <ul className="flex flex-col gap-2 text-sm">
      {items.map((x, i) => <li key={i}><span className="font-medium">{x.area}</span><span className="block text-xs text-muted-foreground">{x.note}</span></li>)}
    </ul>
  );
}

function AnalysisBody({ a, staff }: { a: Analysis; staff?: boolean }) {
  return (
    <>
      <div>
        <p className="text-lg font-semibold leading-snug">{a.headline}</p>
        {a.summary && <p className="mt-1 text-sm text-muted-foreground">{a.summary}</p>}
      </div>
      <div className="grid gap-5 md:grid-cols-2">
        <Section icon={TrendingUp} title="Moving forward"><Areas items={a.moving_forward} none="Nothing stands out." /></Section>
        <Section icon={CircleSlash} title="Stalled or slipping"><Areas items={a.stalled} none="Nothing stalled." /></Section>
      </div>
      {(a.projects_at_risk.length > 0 || a.recurring_blockers.length > 0) && (
        <div className="grid gap-5 md:grid-cols-2">
          <section className="rounded-md border border-warning/40 bg-warning/5 p-3">
            <h3 className="mb-2 flex items-center gap-1.5 text-sm font-semibold"><AlertTriangle className="size-4 text-warning" aria-hidden /> Projects at risk</h3>
            {a.projects_at_risk.length === 0 ? <p className="text-sm text-muted-foreground">None.</p> : (
              <ul className="flex flex-col gap-2 text-sm">
                {a.projects_at_risk.map((x, i) => <li key={i}><span className="font-medium">{x.project}</span><span className="block text-xs text-muted-foreground">{x.why}</span></li>)}
              </ul>
            )}
          </section>
          <section className="rounded-md border border-warning/40 bg-warning/5 p-3">
            <h3 className="mb-2 flex items-center gap-1.5 text-sm font-semibold"><AlertTriangle className="size-4 text-warning" aria-hidden /> Blockers that keep coming back</h3>
            {a.recurring_blockers.length === 0 ? <p className="text-sm text-muted-foreground">None.</p> : (
              <ul className="list-disc pl-5 text-sm">{a.recurring_blockers.map((x, i) => <li key={i}>{x}</li>)}</ul>
            )}
          </section>
        </div>
      )}
      <div className="grid gap-5 md:grid-cols-2">
        {a.time && <Section icon={Sparkles} title="Where the time goes"><p className="text-sm text-muted-foreground">{a.time}</p></Section>}
        {a.trend && <Section icon={Sparkles} title="Against the period before"><p className="text-sm text-muted-foreground">{a.trend}</p></Section>}
      </div>
      <div className="grid gap-5 md:grid-cols-2">
        <Section icon={UserRoundSearch} title="Who needs attention">
          {a.attention.length === 0 ? <p className="text-sm text-muted-foreground">No one in particular.</p> : (
            <ul className="flex flex-col gap-2 text-sm">
              {a.attention.map((x, i) => (
                <li key={i}>
                  {/* Employees can't open a colleague's progress page: the name alone. */}
                  {x.employee_id && !staff ? <Link href={`/weekly-report/people/${x.employee_id}`} className="font-medium hover:underline">{x.name}</Link> : <span className="font-medium">{x.name}</span>}
                  <span className="block text-xs text-muted-foreground">{x.why}</span>
                </li>
              ))}
            </ul>
          )}
        </Section>
        <Section icon={Lightbulb} title="Suggested next steps">
          {a.recommendations.length === 0 ? <p className="text-sm text-muted-foreground">Nothing in particular.</p> : (
            <ol className="flex flex-col gap-2 text-sm">
              {a.recommendations.map((x, i) => (
                <li key={i} className="flex gap-2">
                  <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary">{i + 1}</span>
                  <span>{x}</span>
                </li>
              ))}
            </ol>
          )}
        </Section>
      </div>
    </>
  );
}

const VERDICT: Record<string, { label: string; variant: "success" | "outline" | "warning" | "destructive"; hint: string }> = {
  strong: { label: "Strong", variant: "success", hint: "Income per person-week 1.5 times the middle project's or more" },
  fair: { label: "Fair", variant: "outline", hint: "Income per person-week about the middle project's" },
  weak: { label: "Weak", variant: "warning", hint: "Income per person-week under half the middle project's" },
  no_income: { label: "No income", variant: "destructive", hint: "A customer's project that took time and brought nothing in these weeks" },
};

/** The figures week by week: the period before, then this one (the last week still in progress). */
function WeekByWeek({ d }: { d: CompanyProgress }) {
  const rows = d.series.map((w) => ({
    label: `${shortWeek(w.week_start)}${w.in_progress ? "*" : ""}`,
    onTime: w.on_time_rate === null || w.on_time_rate === undefined ? null : Math.round(Number(w.on_time_rate) * 100),
    done: w.completion === null || w.completion === undefined ? null : Math.round(Number(w.completion) * 100),
    time: Number(w.person_weeks),
    help: w.help,
    trouble: w.at_risk + w.blocked,
    income: w.income === null || w.income === undefined ? null : Math.round(Number(w.income)),
    expenses: w.expenses === null || w.expenses === undefined ? null : Math.round(Number(w.expenses)),
  }));
  const span = `The ${d.weeks} weeks before, then these ${d.weeks}; * this week, still in progress.`;
  const expenses = d.money?.expenses !== null && d.money?.expenses !== undefined;
  return (
    <div className="mb-6 grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader><CardTitle>Reports and plans, week by week</CardTitle><CardDescription>{span}</CardDescription></CardHeader>
        <CardContent>
          <TrendChart label="Reports on time and plan done by week" data={rows} unit="%" height={200} yDomain={[0, 100]}
            lines={[{ key: "onTime", label: "On time", color: SERIES[0] }, { key: "done", label: "Plan done", color: SERIES[1] }]} />
        </CardContent>
      </Card>
      <Card>
        {d.money ? (
          <>
            <CardHeader>
              <CardTitle>{expenses ? "Income and expenses" : d.money.whole_company || d.staff ? "Income" : "Revenue credited"}, week by week</CardTitle>
              <CardDescription>In {d.money.currency}. {span}</CardDescription>
            </CardHeader>
            <CardContent>
              <TrendChart label="Money by week" data={rows} height={200}
                lines={[{ key: "income", label: d.money.whole_company ? "Income" : "Revenue", color: SERIES[0] }, ...(expenses ? [{ key: "expenses", label: "Expenses", color: SERIES[2] }] : [])]} />
            </CardContent>
          </>
        ) : (
          <>
            <CardHeader><CardTitle>Time and trouble, week by week</CardTitle><CardDescription>{span}</CardDescription></CardHeader>
            <CardContent>
              <TrendChart label="Time, help requests and projects at risk or blocked by week" data={rows} height={200}
                lines={[{ key: "time", label: "Person-weeks", color: SERIES[0] }, { key: "help", label: "Help requests", color: SERIES[1] }, { key: "trouble", label: "At risk or blocked", color: SERIES[2] }]} />
            </CardContent>
          </>
        )}
      </Card>
    </div>
  );
}

function AnalysisCard({ d, params }: { d: CompanyProgress; params: Record<string, string> }) {
  const qc = useQueryClient();
  const can = useCan();
  const make = useMutation({
    mutationFn: () => api.post<CompanyProgress>("/work-reports/company/analysis", undefined, { query: params }),
    onSuccess: (s) => qc.setQueryData(["weekly", "company", params], s),
  });
  if (d.staff) {
    const a = d.analysis;
    return a ? (
      <Card className="mb-6 overflow-hidden border-primary/25 bg-gradient-to-br from-primary/[0.05] via-card to-card">
        <CardHeader>
          <CardTitle className="flex items-center gap-2"><Sparkles className="size-4 text-primary" aria-hidden /> AI analysis</CardTitle>
          <CardDescription>From {d.groups.length ? "your group" : "everyone"}&apos;s weekly reports of these {d.weeks} weeks. Made {formatDateTime(a.generated_at)}.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-5">
          <AnalysisBody a={a} staff />
          <p className="text-xs text-muted-foreground">Written by AI from the reports alone: a starting point for a conversation, not a rating.</p>
        </CardContent>
      </Card>
    ) : null;
  }
  if (!d.available) {
    return can("settings.manage") ? (
      <Card className="mb-6 border-dashed">
        <CardContent className="flex flex-wrap items-center gap-3 py-4 text-sm text-muted-foreground">
          <Sparkles className="size-4" aria-hidden />
          An AI analysis of everyone&apos;s reports (what moved, what stalled, who needs attention) appears here once AI is set up.
          <Button variant="outline" size="sm" className="ml-auto" asChild><Link href="/settings/ai">Set up AI</Link></Button>
        </CardContent>
      </Card>
    ) : null;
  }
  const a = d.analysis;
  const busy = d.running || make.isPending;
  const error = make.error instanceof ApiError ? make.error.message : make.isError ? "Could not start the analysis" : d.error;
  return (
    <Card className="mb-6 overflow-hidden border-primary/25 bg-gradient-to-br from-primary/[0.05] via-card to-card">
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <CardTitle className="flex items-center gap-2"><Sparkles className="size-4 text-primary" aria-hidden /> AI analysis</CardTitle>
          <CardDescription>
            From everyone&apos;s weekly reports of these {d.weeks} weeks, the figures week by week{d.money ? ", and the money" : ""}.{" "}
            {a && <>Made {formatDateTime(a.generated_at)} by {a.model}{d.stale && !busy ? "; the reports changed since" : ""}.</>}
            {can("reports.financial") && (
              <>
                {" "}
                <Link href="/reports/overview?view=brief" className="text-primary hover:underline">
                  See this week&apos;s Company Brief →
                </Link>
                <span className="block text-xs">The brief quotes the latest of these analyses, with the money, customers, bids and Watchlist.</span>
              </>
            )}
          </CardDescription>
        </div>
        <Button variant={a && !d.stale ? "outline" : "default"} size="sm" loading={busy} onClick={() => make.mutate()}>
          {!busy && <RefreshCw />} {a ? "Refresh" : "Make the analysis"}
        </Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        {error && !busy && <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}
        {busy && (
          <div className="flex flex-col gap-2" aria-label="Reading the reports">
            <p className="text-sm text-muted-foreground">
              Reading {d.people.length} people&apos;s reports… This takes a minute or two. You can leave the page: it carries on.
            </p>
            {!a && <><Skeleton className="h-6 w-3/4" /><Skeleton className="h-16 w-full" /></>}
          </div>
        )}
        {a ? <AnalysisBody a={a} /> : !busy && <p className="text-sm text-muted-foreground">Not made yet for this period. It reads every report, so it&apos;s made when you ask.</p>}
        <p className="text-xs text-muted-foreground">Written by AI from the reports alone: a starting point for a conversation, not a rating. Names are never sent to the AI.</p>
      </CardContent>
    </Card>
  );
}

/** Everyone's weekly reports, counted and read by AI (apps/api/app/modules/work_reports/company.py): the "Company"
 * view of the weekly report, for those who review everyone's reports. */
export function CompanyProgressView({ staff = false }: { staff?: boolean }) {
  const financials = useCan()("projects.read_financials", "all");
  // ?weeks=4 opens that period: the Company Brief links here to the analysis it quoted.
  const asked = Number(useSearchParams().get("weeks"));
  const [weeks, setWeeks] = useState<(typeof PERIODS)[number]>(PERIODS.find((p) => p === asked) ?? 8);
  const [department, setDepartment] = useState("");
  const departments = useDepartments(!staff);
  const params: Record<string, string> = { weeks: String(weeks), ...(department ? { department_id: department } : {}) };
  const q = useQuery({
    queryKey: ["weekly", "company", params],
    queryFn: () => api.get<CompanyProgress>("/work-reports/company", params),
    placeholderData: keepPreviousData,
    // While the analysis is being made in the background.
    refetchInterval: (query) => (query.state.data?.running ? 4000 : false),
  });
  const d = q.data;
  const now = d?.current;
  const before = d?.previous;
  const verdicts = Object.keys(VERDICT);
  const projects = useSort(d?.projects, {
    name: (p) => p.project_name,
    people: (p) => p.people,
    weeks: (p) => p.person_weeks,
    income: (p) => p.income,
    per_week: (p) => p.income_per_week,
    verdict: (p) => (p.verdict ? verdicts.length - verdicts.indexOf(p.verdict) : null), // best first
    marked: (p) => p.blocked * 1000 + p.at_risk, // the most trouble first
  });
  const people = useSort(d?.people, {
    name: (p) => p.name,
    reports: (p) => (p.owed ? p.submitted / p.owed : null),
    done: (p) => p.completion,
    revenue: (p) => p.revenue,
    flags: (p) => p.carried.filter((c) => c.state === "open").length + p.missing + p.help + p.blocked,
  });

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div role="tablist" aria-label="Period" className="flex w-fit gap-1 rounded-lg border bg-card p-1">
          {PERIODS.map((s) => (
            <button key={s} role="tab" aria-selected={weeks === s} onClick={() => setWeeks(s)}
              className={cn("rounded-md px-3 py-1 text-sm", weeks === s ? "bg-primary text-primary-foreground" : "hover:bg-muted")}>
              {s} weeks
            </button>
          ))}
        </div>
        {!staff && (
          <Select aria-label="Department" className="h-9 w-auto min-w-48" value={department} onChange={(e) => setDepartment(e.target.value)}>
            <option value="">All departments</option>
            {departments.data?.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </Select>
        )}
        {/* An employee reads their group's: those who manage more than one pick which. */}
        {staff && d && d.groups.length > 1 && (
          <Select aria-label="Group" className="h-9 w-auto min-w-48" value={d.department_id ?? ""} onChange={(e) => setDepartment(e.target.value)}>
            {d.groups.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </Select>
        )}
        {staff && d && d.groups.length === 1 && <span className="text-sm font-medium">{d.groups[0]?.name}</span>}
        {d && <span className="text-sm text-muted-foreground">{weekLabel(d.first_week).split(/\s[–-]\s/)[0]} to {weekLabel(d.last_week)}, this week included</span>}
      </div>

      {q.isError ? (
        q.error instanceof ApiError && q.error.status === 403 ? (
          <EmptyState title={staff ? "No group progress for you" : "Not available"} description={q.error.message} />
        ) : <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !d || !now || !before ? <TableSkeleton /> : now.people === 0 ? (
        <EmptyState title="No weekly reports in this period" description={staff ? "Pick a longer period." : "Pick a longer period or another department."} />
      ) : (
        <>
          <div className={cn("mb-6 grid gap-4 sm:grid-cols-2", d.money ? "lg:grid-cols-5" : "lg:grid-cols-4")}>
            {d.money && (
              <StatTile label={d.money.whole_company || d.staff ? "Income" : "Revenue credited"} value={formatMoney(d.money.income, d.money.currency, 0)}
                hint={d.money.expenses !== null && d.money.expenses !== undefined ? `Expenses ${formatMoney(d.money.expenses, d.money.currency, 0)}` : d.money.whole_company ? "Received from clients in these weeks" : d.staff ? "Credited to your group's people in these weeks" : "To this department's people"}
                delta={<Delta current={Number(d.money.income)} previous={Number(d.money.income_before)} suffix={`vs the ${d.weeks} weeks before`} />} />
            )}
            <StatTile label="Reports on time" value={pct(now.on_time_rate)} hint={`${now.people} people; ${now.missing} missing, submitted at all ${pct(now.submitted_rate)}`}
              tone={n(now.on_time_rate) !== null && n(now.on_time_rate)! < 0.5 ? "bad" : undefined}
              delta={<Change now={n(now.on_time_rate)} before={n(before.on_time_rate)} points weeks={d.weeks} />} />
            <StatTile label="Plan done" value={pct(now.completion)} hint="Average of the weeks marked; partly counts half"
              delta={<Change now={n(now.completion)} before={n(before.completion)} points weeks={d.weeks} />} />
            <StatTile label="Help requests" value={now.help} hint="Weeks someone asked their manager for help"
              delta={<Change now={now.help} before={before.help} goodWhenUp={false} weeks={d.weeks} />} />
            <StatTile label="Projects blocked" value={now.blocked} hint={`Project-weeks marked blocked; at risk: ${now.at_risk}`}
              tone={now.blocked > 0 ? "bad" : undefined}
              delta={<Change now={now.blocked} before={before.blocked} goodWhenUp={false} weeks={d.weeks} />} />
          </div>

          <AnalysisCard d={d} params={params} />

          <WeekByWeek d={d} />

          <div className="flex flex-col gap-6">
            <Card>
              <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <CardTitle>Where the time went</CardTitle>
                  <CardDescription>
                    Projects in the reports, most time first. Person-weeks: one person&apos;s whole week is 1.
                    {d.money && (d.staff ? <> Income {d.money.whole_company ? "received for the project" : "credited to your group's people"} in these weeks, and per person-week.</> : <> Income {d.money.whole_company ? "received for the project" : "credited to this department's people"} in these weeks, per person-week against the middle project{d.money.middle_per_week ? ` (${formatMoney(d.money.middle_per_week, d.money.currency, 0)})` : ""}.</>)}
                  </CardDescription>
                </div>
                {/* The same time against income over months, where payment timing evens out. */}
                {financials && <Button variant="outline" size="sm" asChild><Link href="/reports/project-effectiveness"><Timer /> Project Effectiveness</Link></Button>}
              </CardHeader>
              <CardContent className="overflow-x-auto p-0">
                <Table>
                  <THead>
                    <TR>
                      <SortTH sort={projects.head("name")}>Project</SortTH>
                      <SortTH sort={projects.head("people")} className="text-right">People</SortTH>
                      <SortTH sort={projects.head("weeks")} className="text-right">Person-weeks</SortTH>
                      {d.money && (
                        <>
                          <SortTH sort={projects.head("income")} className="text-right">Income</SortTH>
                          <SortTH sort={projects.head("per_week")} className="whitespace-nowrap text-right">Per person-week</SortTH>
                          {!d.staff && <SortTH sort={projects.head("verdict")}>Against the middle</SortTH>}
                        </>
                      )}
                      <SortTH sort={projects.head("marked")} title="Sorts by blocked, then at risk">Marked</SortTH>
                    </TR>
                  </THead>
                  <TBody>
                    {d.projects.length === 0 && <TR><TD colSpan={d.money ? (d.staff ? 6 : 7) : 4} className="text-center text-muted-foreground">No projects reported.</TD></TR>}
                    {projects.rows.map((p) => {
                      const v = p.verdict ? VERDICT[p.verdict] : null;
                      return (
                        <TR key={p.project_id}>
                          <TD>
                            {d.staff ? <span className="font-medium">{p.project_name}</span> : <Link href={`/projects/${p.project_id}`} className="font-medium hover:underline">{p.project_name}</Link>}
                            {d.money && !p.customer && <span className="ml-1 text-xs text-muted-foreground">internal</span>}
                          </TD>
                          <TD className="text-right tabular">{p.people}</TD>
                          <TD className="text-right tabular">{Number(p.person_weeks).toFixed(1)}</TD>
                          {d.money && (
                            <>
                              <TD className="whitespace-nowrap text-right tabular">{formatAmount(p.income, 0)}</TD>
                              <TD className="whitespace-nowrap text-right tabular">{formatAmount(p.income_per_week, 0)}</TD>
                              {!d.staff && <TD>{v && <Badge variant={v.variant} className="whitespace-nowrap" title={v.hint}>{v.label}</Badge>}</TD>}
                            </>
                          )}
                          <TD>
                            <span className="flex flex-wrap gap-1 [&>*]:whitespace-nowrap">
                              {p.on_track > 0 && <Badge variant="success">On track {p.on_track}</Badge>}
                              {p.at_risk > 0 && <Badge variant="warning">At risk {p.at_risk}</Badge>}
                              {p.blocked > 0 && <Badge variant="destructive">Blocked {p.blocked}</Badge>}
                            </span>
                          </TD>
                        </TR>
                      );
                    })}
                  </TBody>
                </Table>
                {d.money && d.money.unreported.length > 0 && (
                  <p className="border-t p-3 text-xs text-muted-foreground">
                    Income with no time reported: {d.money.unreported.map((u) => `${u.project_name} ${formatAmount(u.income, 0)}`).join(", ")}.
                  </p>
                )}
              </CardContent>
            </Card>
            {!d.staff && <Card>
              <CardHeader><CardTitle>People</CardTitle><CardDescription>Their reports in these weeks, tasks they planned several weeks running, and the line from their own AI summary.</CardDescription></CardHeader>
              <CardContent className="overflow-x-auto p-0">
                <Table>
                  <THead>
                    <TR>
                      <SortTH sort={people.head("name")}>Name</SortTH>
                      <SortTH sort={people.head("reports")} className="text-right" title="Sorts by the share of reports sent">Reports</SortTH>
                      <SortTH sort={people.head("done")} className="text-right">Plan done</SortTH>
                      {d.money && <SortTH sort={people.head("revenue")} className="text-right">Revenue</SortTH>}
                      <SortTH sort={people.head("flags")} title="Sorts by how many flags">Flags</SortTH>
                    </TR>
                  </THead>
                  <TBody>
                    {people.rows.map((p) => {
                      const done = n(p.completion);
                      const was = n(p.completion_before);
                      const open = p.carried.filter((c) => c.state === "open");
                      return (
                        <TR key={p.employee_id}>
                          <TD className="min-w-48 max-w-xl">
                            <Link href={`/weekly-report/people/${p.employee_id}`} className="font-medium hover:underline">{p.name}</Link>
                            {p.headline && <span className="block truncate text-xs text-muted-foreground" title={p.headline}>{p.headline}</span>}
                          </TD>
                          <TD className="whitespace-nowrap text-right tabular" title={`${p.on_time} on time, ${p.submitted - p.on_time} late, ${p.missing} missing`}>{p.submitted}/{p.owed}</TD>
                          <TD className="whitespace-nowrap text-right tabular">
                            {pct(p.completion)}
                            {done !== null && was !== null && done !== was && (
                              <span className={cn("ml-1 text-xs", done > was ? "text-success" : "text-destructive")}>{done > was ? "▲" : "▼"}</span>
                            )}
                          </TD>
                          {d.money && (
                            <TD className="whitespace-nowrap text-right tabular" title={`Credited to them; the ${d.weeks} weeks before: ${formatAmount(p.revenue_before, 0)}`}>
                              {formatAmount(p.revenue, 0)}
                            </TD>
                          )}
                          <TD>
                            <span className="flex flex-wrap gap-1 [&>*]:whitespace-nowrap">
                              {open.length > 0 && (
                                <Badge variant="warning" title={open.map((c) => `${c.text} (${c.weeks} weeks)`).join("\n")}>
                                  {open.length} carried over
                                </Badge>
                              )}
                              {p.missing > 0 && <Badge variant="destructive">{p.missing} missing</Badge>}
                              {p.help > 0 && <Badge variant="warning">Asked for help {p.help}×</Badge>}
                              {p.blocked > 0 && <Badge variant="destructive">Blocked {p.blocked}×</Badge>}
                            </span>
                          </TD>
                        </TR>
                      );
                    })}
                  </TBody>
                </Table>
              </CardContent>
            </Card>}
          </div>
        </>
      )}
    </>
  );
}
