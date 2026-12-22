"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowDownRight, ArrowUpRight, ClipboardList, Lightbulb, ListChecks, Minus, RefreshCw, Sparkles, Wallet } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { AiFeedback } from "@/components/ai/feedback";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import type { CompanyBriefPage, GroupBriefManager } from "@/lib/types";
import { cn, formatDate, formatDateTime } from "@/lib/utils";

type Content = NonNullable<CompanyBriefPage["content"]>;
type Links = Content["actions"][number]["links"];

const SEVERITY = {
  high: { label: "Serious", variant: "destructive" },
  medium: { label: "Worth a look", variant: "warning" },
  low: { label: "Minor", variant: "muted" },
} as const;

const DIRECTION = {
  up: { icon: ArrowUpRight, className: "text-success", label: "Better" },
  down: { icon: ArrowDownRight, className: "text-destructive", label: "Worse" },
  flat: { icon: Minus, className: "text-muted-foreground", label: "About the same" },
} as const;

/** Where a point comes from: links to the pages that prove it. */
function Sources({ links }: { links: Links }) {
  if (!links.length) return null;
  return (
    <span className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-xs">
      {links.map((l) => <Link key={l.ref} href={l.href} className="text-primary hover:underline">{l.label} →</Link>)}
    </span>
  );
}

function Section({ icon: Icon, title, children, className }: { icon: typeof Sparkles; title: string; children: React.ReactNode; className?: string }) {
  return (
    <section className={className}>
      <h2 className="mb-2 flex items-center gap-1.5 text-sm font-semibold"><Icon className="size-4 text-primary" aria-hidden /> {title}</h2>
      {children}
    </section>
  );
}

function Brief({ c, group }: { c: Content; group: boolean }) {
  return (
    <div className="flex flex-col gap-6">
      <div>
        <p className="text-xl font-semibold leading-snug">{c.headline}</p>
        {c.summary && <p className="mt-2 text-sm text-muted-foreground">{c.summary}</p>}
      </div>

      <Section icon={ListChecks} title="This week's actions" className="rounded-md border border-primary/30 bg-primary/5 p-4">
        {c.actions.length === 0 ? <p className="text-sm text-muted-foreground">Nothing in particular.</p> : (
          <ol className="flex flex-col gap-3 text-sm">
            {c.actions.map((a, i) => (
              <li key={i} className="flex gap-2">
                <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary">{i + 1}</span>
                <span className="min-w-0">
                  <span className="font-medium">{a.action}</span>
                  {a.owner && <Badge variant="outline" className="ml-2">{a.owner}</Badge>}
                  {a.why && <span className="block text-xs text-muted-foreground">{a.why}</span>}
                  <Sources links={a.links} />
                </span>
              </li>
            ))}
          </ol>
        )}
      </Section>

      <div className="grid gap-6 md:grid-cols-2">
        <Section icon={Sparkles} title="What changed">
          {c.changes.length === 0 ? <p className="text-sm text-muted-foreground">Nothing stands out.</p> : (
            <ul className="flex flex-col gap-3 text-sm">
              {c.changes.map((x, i) => {
                const d = DIRECTION[x.direction];
                return (
                  <li key={i} className="flex gap-2">
                    <d.icon className={cn("mt-0.5 size-4 shrink-0", d.className)} aria-label={d.label} />
                    <span className="min-w-0">
                      <span className="font-medium">{x.title}</span>
                      <span className="block text-xs text-muted-foreground">{x.detail}</span>
                      <Sources links={x.links} />
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
        </Section>
        <Section icon={AlertTriangle} title="Risks">
          {c.risks.length === 0 ? <p className="text-sm text-muted-foreground">None.</p> : (
            <ul className="flex flex-col gap-3 text-sm">
              {c.risks.map((x, i) => (
                <li key={i}>
                  <span className="font-medium">{x.title}</span> <Badge variant={SEVERITY[x.severity].variant}>{SEVERITY[x.severity].label}</Badge>
                  <span className="block text-xs text-muted-foreground">{x.detail}</span>
                  <Sources links={x.links} />
                </li>
              ))}
            </ul>
          )}
        </Section>
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        <Section icon={Wallet} title={group ? "Your group's outlook" : "Cash over the next 90 days"}>
          <p className="text-sm text-muted-foreground">{c.cash_outlook || "—"}</p>
          {group
            ? <Link href="/reports/overview" className="mt-1 inline-block text-xs text-primary hover:underline">Group overview →</Link>
            : <Link href="/reports/forecast" className="mt-1 inline-block text-xs text-primary hover:underline">Revenue forecast →</Link>}
        </Section>
        <Section icon={Lightbulb} title="Opportunities">
          {c.opportunities.length === 0 ? <p className="text-sm text-muted-foreground">None in particular.</p> : (
            <ul className="flex flex-col gap-3 text-sm">
              {c.opportunities.map((x, i) => (
                <li key={i}>
                  <span className="font-medium">{x.title}</span>
                  <span className="block text-xs text-muted-foreground">{x.detail}</span>
                  <Sources links={x.links} />
                </li>
              ))}
            </ul>
          )}
        </Section>
      </div>

      {!group && <TeamSource c={c} />}
    </div>
  );
}

/** Where the team points come from: the AI analysis of everyone's weekly reports (Weekly Report → Company). */
function TeamSource({ c }: { c: Content }) {
  const href = c.team_weeks ? `/weekly-report/company?weeks=${c.team_weeks}` : "/weekly-report/company";
  return (
    <p className="flex items-start gap-2 rounded-md border border-dashed px-3 py-2 text-xs text-muted-foreground">
      <ClipboardList className="mt-0.5 size-3.5 shrink-0" aria-hidden />
      <span>
        {c.team_analysis_at ? (
          <>
            The team points come from the AI analysis of everyone&apos;s weekly reports over {c.team_weeks} weeks, made {formatDateTime(c.team_analysis_at)}.{" "}
            <Link href={href} className="text-primary hover:underline">Open it, or refresh it there →</Link>
          </>
        ) : (
          <>
            The team points come from the weekly-report figures only: no AI analysis of everyone&apos;s reports had been made.{" "}
            <Link href={href} className="text-primary hover:underline">Make one under Weekly Report → Company →</Link>
          </>
        )}
      </span>
    </p>
  );
}

/** The weekly AI brief (reporting/brief.py), on Finance Reports → Overview: made on Monday night, or on demand; past
 * weeks stay readable. `group`: a department manager's Group Brief, on their group only. Finance and administrators
 * can also open any manager's Group Brief, to see what each manager is told. */
export function CompanyBriefView({ group = false }: { group?: boolean }) {
  const [week, setWeek] = useState<string | null>(null);
  const [manager, setManager] = useState(""); // finance: "" for the Company Brief, or a manager's employee id
  const qc = useQueryClient();
  const managers = useQuery({
    queryKey: ["report-brief-groups"],
    queryFn: () => api.get<GroupBriefManager[]>("/reports/brief/groups"),
    enabled: !group,
  });
  const ofGroup = group || !!manager;
  const path = ofGroup ? "/reports/brief/group" : "/reports/brief";
  const q = useQuery({
    queryKey: ["report-brief", group, manager, week],
    queryFn: () => api.get<CompanyBriefPage>(path, { week: week ?? undefined, manager_id: manager || undefined }),
    // While it is being made in the background.
    refetchInterval: (query) => (query.state.data?.running ? 4000 : false),
  });
  const make = useMutation({
    mutationFn: () => api.post<CompanyBriefPage>(path, undefined, { query: { manager_id: manager || undefined } }),
    onSuccess: (data) => {
      setWeek(null);
      qc.setQueryData(["report-brief", group, manager, null], data);
    },
  });
  const pick = (id: string) => {
    setManager(id);
    setWeek(null);
  };
  const b = q.data;
  const busy = !!b?.running || make.isPending;
  const error = make.error instanceof ApiError ? make.error.message : make.isError ? "Could not start the brief" : b?.error;
  const isThisWeek = b && b.week_start === b.this_week;

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center justify-end gap-3">
        {!group && !!managers.data?.length && (
          <Select aria-label="Whose brief" value={manager} onChange={(e) => pick(e.target.value)} className="mr-auto w-72">
            <option value="">The company</option>
            {managers.data.map((m) => (
              <option key={m.manager_id} value={m.manager_id}>
                Group: {m.name}{m.departments.length ? ` (${m.departments.join(", ")})` : ""}{m.latest_week ? "" : " · none yet"}
              </option>
            ))}
          </Select>
        )}
        {b && (
          <div className="flex items-center gap-2">
            {b.weeks.length > 0 && (
              <Select aria-label="Week" value={b.week_start} onChange={(e) => setWeek(e.target.value)} className="w-48">
                {!b.weeks.some((w) => w.week_start === b.week_start) && <option value={b.week_start}>Week of {formatDate(b.week_start)}</option>}
                {b.weeks.map((w) => <option key={w.week_start} value={w.week_start}>Week of {formatDate(w.week_start)}</option>)}
              </Select>
            )}
            {b.ai_ready && (
              <Button variant="outline" loading={busy} onClick={() => make.mutate()}>
                {!busy && <RefreshCw />} {b.content && isThisWeek ? "Make again" : "Make this week's"}
              </Button>
            )}
          </div>
        )}
      </div>
      {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !b ? <TableSkeleton /> : (
        <div className="flex flex-col gap-4">
          {error && (
            <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">{error}</p>
          )}
          {busy && <p className="text-sm text-muted-foreground">Making the brief: the AI is reading this week&apos;s figures{group ? " for your group" : manager ? " for this group" : ""}. This takes up to a minute.</p>}
          {b.content ? (
            <Card>
              <CardHeader>
                <CardTitle>Week of {formatDate(b.week_start)}</CardTitle>
                <CardDescription>
                  {b.generated_at && <>Made {formatDateTime(b.generated_at)}</>}{b.model && <> · {b.model}</>}. The AI can be wrong: check a point against its page before acting on it.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <Brief c={b.content} group={ofGroup} />
                {b.id && <AiFeedback className="mt-6" feature={ofGroup ? "group_brief" : "company_brief"} subjectId={b.id} model={b.model} promptVersion={b.content.prompt_version} />}
                {b.facts && (
                  <details className="mt-6 text-sm">
                    <summary className="cursor-pointer text-muted-foreground">What the AI read</summary>
                    <pre className="mt-2 max-h-[32rem] overflow-auto whitespace-pre-wrap rounded-md bg-muted/50 p-3 text-xs">{b.facts}</pre>
                  </details>
                )}
              </CardContent>
            </Card>
          ) : !busy && (
            <EmptyState
              title={b.ai_ready ? "No brief for this week yet" : "AI isn't set up"}
              description={
                b.ai_ready
                  ? "The brief is made every Monday night. Make this week's now with the button above."
                  : "An administrator sets up AI under Settings → AI. The brief is then made every Monday night."
              }
            />
          )}
        </div>
      )}
    </>
  );
}
