"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Briefcase, Building2, HandCoins, Siren, Sparkles, Target, UserRound, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { StatTile } from "@/components/charts/charts";
import { FormField } from "@/components/erp/form-field";
import { AiFeedback } from "@/components/ai/feedback";
import { FindingHistory, STATE_LABEL } from "@/components/reports/finding-history";
import { MyWatchlist } from "@/components/reports/my-watchlist";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Checkbox, Select, Textarea } from "@/components/ui/input";
import { Badge, Card, CardContent, Label } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { formatAmount } from "@/lib/money";
import { useProjects } from "@/lib/queries";
import { useCan } from "@/lib/session";
import type { FindingExplanation, NotClient, Watchlist, WatchFlag, WatchHistory } from "@/lib/types";

type Pattern = Watchlist["customers"][number];
import { cn, formatDate, formatDateTime } from "@/lib/utils";

type Kind = WatchFlag["kind"];

const KINDS: { key: Kind; label: string; icon: typeof UserRound }[] = [
  { key: "employee", label: "Employees", icon: UserRound },
  { key: "customer", label: "Customers", icon: Building2 },
  { key: "project", label: "Projects", icon: Briefcase },
  { key: "incident", label: "Incidents", icon: Siren },
  // Work with no money coming in for it (reporting/income.py): weekly reports, time logged and won bids.
  { key: "income", label: "Possible unrecorded income", icon: HandCoins },
  // A department manager's group against its target (Settings → Departments), shown once a target is set.
  { key: "group", label: "Group targets", icon: Target },
];

const SEVERITY = {
  high: { label: "Serious", variant: "destructive" },
  medium: { label: "Worth a look", variant: "warning" },
  low: { label: "Minor", variant: "muted" },
} as const;

/** Finance sees the whole company; a department manager their group; anyone else with reports.my_performance their
 * own (Settings → Roles). */
export default function WatchlistPage() {
  const can = useCan();
  if (can("reports.financial")) return <CompanyWatchlist />;
  return can("salary.read", "department") ? <CompanyWatchlist group /> : <MyWatchlist />;
}

/** The company's findings, or (group) the ones about a department manager's group: its people, their projects and
 * those projects' customers. Teaching the checks names (and the AI's reading) stays with finance. */
function CompanyWatchlist({ group = false }: { group?: boolean }) {
  const q = useQuery({ queryKey: ["report-watchlist"], queryFn: () => api.get<Watchlist>("/reports/watchlist") });
  const [kind, setKind] = useState<Kind | null>(null);
  const [seriousOnly, setSeriousOnly] = useState(false);
  const [tab, setTab] = useState<"findings" | "customers" | "projects" | "history">("findings");
  // Findings someone has seen or snoozed are set aside, so the list shows what still needs attention.
  const [state, setState] = useState<"open" | "seen" | "snoozed" | "all">("open");
  const [acting, setActing] = useState<{ flag: WatchFlag; action: "seen" | "snooze" } | null>(null);
  // "Work for someone who isn't a customer here": teach the checks what the name is.
  const [naming, setNaming] = useState<{ flag: WatchFlag; as: "project" | "not_client" } | null>(null);
  const qc = useQueryClient();
  const reopen = useMutation({
    mutationFn: (id: string) => api.post(`/reports/watchlist/findings/${id}`, { action: "reopen" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["report-watchlist"] }),
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not update"),
  });
  const history = useQuery({
    queryKey: ["report-watchlist", "history"],
    queryFn: () => api.get<WatchHistory[]>("/reports/watchlist/history"),
    enabled: tab === "history",
  });
  const w = q.data;
  const base = w?.base_currency ?? "";
  const inState = (f: WatchFlag) => state === "all" || f.state === state;
  const flags = (w?.flags ?? []).filter((f) => inState(f) && (!kind || f.kind === kind) && (!seriousOnly || f.severity === "high"));
  const open = (w?.flags ?? []).filter((f) => f.state === "open");
  const count = (k: Kind) => open.filter((f) => f.kind === k).length;
  const serious = (k: Kind) => open.filter((f) => f.kind === k && f.severity === "high").length;
  const stateCount = (st: string) => (w?.flags ?? []).filter((f) => st === "all" || f.state === st).length;

  return (
    <>
      <PageHeader
        title="Watchlist"
        description={
          <>
            {group && <strong>Your group: you, the people in the departments you manage, their projects and those projects&apos; customers. </strong>}
            Employees, customers and projects that left their usual pattern or perform poorly, and sudden incidents. Each is compared with its own usual
            level, so small customers and new people aren&apos;t flagged for being small. <strong>Possible unrecorded income</strong>: work for a
            customer week after week (in weekly reports or time logged) with no money in from them, clients named in reports who aren&apos;t customers
            here, and won bids that never brought income. Most have an innocent reason; mark them explained with what you found.
            {w && (
              <span className="mt-1 block text-xs">
                Up to today: now = the last {w.window_days} days ({formatDate(w.now_from)} – {formatDate(w.now_to)}); usual = the average {w.window_days} days
                over the six months before ({formatDate(w.usual_from)} – {formatDate(w.usual_to)}). Customers who haven&apos;t paid for 90 days are no
                longer watched. Salary checks use the last finished salary periods, because salary is calculated per period.
              </span>
            )}
          </>
        }
      />
      {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !w ? <TableSkeleton /> : (
        <>
          <div role="tablist" aria-label="Show" className="mb-4 flex w-fit gap-1 rounded-lg border bg-card p-1">
            {([["findings", `Findings (${open.length})`], ["customers", `Customers (${w.customers.length})`], ["projects", `Projects (${w.projects.length})`], ["history", "History"]] as const).map(([k, text]) => (
              <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
                className={cn("rounded-md px-3 py-1.5 text-sm", tab === k ? "bg-accent font-medium text-accent-foreground" : "text-muted-foreground hover:text-foreground")}>
                {text}
              </button>
            ))}
          </div>
          {tab === "customers" && (
            <PatternTable rows={w.customers} base={base} who="Customer"
              note="Every customer who paid in the last 90 days, most worrying first. Gaps are days between payments; usual is their history, recent the last 3 payments." />
          )}
          {tab === "projects" && (
            <PatternTable rows={w.projects} base={base} who="Project" note="Every active project with payments, most worrying first." />
          )}
          {tab === "history" && (
            <Card className="overflow-x-auto">
              <p className="border-b px-4 py-3 text-sm text-muted-foreground">
                Everything the Watchlist has found, newest first, including what has gone away. Something that goes away and comes back shows twice.
              </p>
              {history.isError ? <ErrorState error={history.error} /> : !history.data ? <TableSkeleton /> : history.data.length === 0 ? (
                <EmptyState title="Nothing found yet" />
              ) : <FindingHistory rows={history.data} />}
            </Card>
          )}
          {tab === "findings" && (
          <>
          <div className={cn("mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3", count("group") > 0 ? "xl:grid-cols-6" : "xl:grid-cols-5")}>
            {KINDS.filter((k) => k.key !== "group" || count("group") > 0).map((k) => (
              <button
                key={k.key}
                type="button"
                aria-pressed={kind === k.key}
                onClick={() => setKind(kind === k.key ? null : k.key)}
                className={cn("rounded-lg text-left ring-primary transition-shadow focus-visible:outline-none focus-visible:ring-2", kind === k.key && "ring-2")}
              >
                <StatTile
                  label={k.label}
                  value={String(count(k.key))}
                  tone={serious(k.key) ? "bad" : undefined}
                  hint={count(k.key) === 0 ? "Nothing unusual" : serious(k.key) ? `${serious(k.key)} serious` : "None serious"}
                />
              </button>
            ))}
          </div>

          <div className="mb-4 flex flex-wrap items-center gap-4 text-sm">
            <div className="flex gap-1 rounded-md border p-0.5" role="radiogroup" aria-label="Which findings">
              {(["open", "seen", "snoozed", "all"] as const).map((st) => (
                <button key={st} type="button" role="radio" aria-checked={state === st} onClick={() => setState(st)}
                  className={cn("rounded px-3 py-1", state === st ? "bg-accent font-medium text-accent-foreground" : "text-muted-foreground")}>
                  {st === "all" ? "All" : STATE_LABEL[st]} ({stateCount(st)})
                </button>
              ))}
            </div>
            <span className="text-muted-foreground">
              {kind ? `Showing ${KINDS.find((k) => k.key === kind)!.label.toLowerCase()}. ` : ""}
              {flags.length} shown
            </span>
            {kind && <button type="button" className="text-primary hover:underline" onClick={() => setKind(null)}>Show all</button>}
            <div className="flex items-center gap-2">
              <Checkbox id="serious" checked={seriousOnly} onChange={(e) => setSeriousOnly(e.target.checked)} />
              <Label htmlFor="serious" className="font-normal">Serious only</Label>
            </div>
          </div>

          {flags.length === 0 ? (
            <EmptyState title={state === "open" && w.flags.length ? "Nothing needs attention" : "Nothing unusual"}
              description={w.flags.length ? "Nothing matches these filters. Seen and snoozed findings are under their own buttons above." : "Everyone and everything is within their usual range."} />
          ) : (
            <ul className="flex flex-col gap-3">
              {flags.map((f, i) => {
                const k = KINDS.find((x) => x.key === f.kind)!;
                const s = SEVERITY[f.severity];
                return (
                  <li key={i}>
                    <Card>
                      <CardContent className="flex flex-col gap-3 py-4 sm:flex-row sm:items-start">
                        <k.icon className="mt-0.5 size-5 shrink-0 text-muted-foreground" aria-label={k.label} />
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-medium">{f.subject}</span>
                            <span className="text-muted-foreground">·</span>
                            <span>{f.title}</span>
                            <Badge variant={s.variant}>{s.label}</Badge>
                          </div>
                          <p className="mt-1 text-sm text-muted-foreground">{f.detail}</p>
                          {(f.evidence ?? []).length > 0 && (
                            <ul className="mt-1.5 flex flex-col gap-0.5 border-l-2 pl-3 text-sm" aria-label="From their weekly reports">
                              {f.evidence!.map((e) => <li key={e}>{e}</li>)}
                            </ul>
                          )}
                          <p className="mt-1 text-xs text-muted-foreground">
                            {f.first_seen && <>Flagged since {formatDate(f.first_seen)}</>}
                            {f.earlier > 0 && <> · also flagged {f.earlier === 1 ? "once" : `${f.earlier} times`} before</>}
                            {f.state !== "open" && (
                              <>
                                {" · "}
                                <span className="font-medium text-foreground">
                                  {f.state === "snoozed" && f.snoozed_until ? `Snoozed until ${formatDate(f.snoozed_until)}` : f.kind === "income" ? "Explained" : "Seen"}
                                </span>
                                {f.acted_by && <> by {f.acted_by}</>}
                              </>
                            )}
                          </p>
                          {f.note && <p className="mt-1 rounded bg-muted/60 px-2 py-1 text-sm">{f.note}</p>}
                          {f.finding_id && <AiReading flag={f} />}
                          {f.finding_id && (
                            <div className="mt-2 flex flex-wrap gap-2">
                              {f.state === "open" ? (
                                <>
                                  {!group && f.code === "unknown_client" && (
                                    <>
                                      <Button size="sm" variant="outline" onClick={() => setNaming({ flag: f, as: "project" })}>Part of a project…</Button>
                                      <Button size="sm" variant="outline" onClick={() => setNaming({ flag: f, as: "not_client" })}>Not a client</Button>
                                    </>
                                  )}
                                  <Button size="sm" variant="outline" onClick={() => setActing({ flag: f, action: "seen" })}>{f.kind === "income" ? "Explained" : "Mark seen"}</Button>
                                  <Button size="sm" variant="ghost" onClick={() => setActing({ flag: f, action: "snooze" })}>Snooze</Button>
                                </>
                              ) : (
                                <Button size="sm" variant="ghost" loading={reopen.isPending} onClick={() => reopen.mutate(f.finding_id!)}>Needs attention again</Button>
                              )}
                            </div>
                          )}
                        </div>
                        {(f.usual != null || f.now != null) && (
                          <dl className="grid shrink-0 grid-cols-2 gap-x-4 text-right text-sm sm:w-56">
                            <dt className="text-xs text-muted-foreground">Usual</dt>
                            <dt className="text-xs text-muted-foreground">Now</dt>
                            <dd className="tabular">{f.usual != null ? (inDays(f.code) ? `${Math.round(Number(f.usual))}` : formatAmount(f.usual)) : "—"}</dd>
                            <dd className={cn("tabular font-medium", f.severity === "high" && "text-destructive")}>{f.now != null ? (inDays(f.code) ? `${Math.round(Number(f.now))}` : formatAmount(f.now)) : "—"}</dd>
                            <dd className="col-span-2 text-xs text-muted-foreground">{inDays(f.code) ? "days between payments" : base}</dd>
                          </dl>
                        )}
                        <Link href={f.href} className="shrink-0 self-start whitespace-nowrap text-sm text-primary hover:underline">Open →</Link>
                      </CardContent>
                    </Card>
                  </li>
                );
              })}
            </ul>
          )}
          {!group && <NotClients />}
          </>
          )}
        </>
      )}
      {acting && <ActDialog flag={acting.flag} action={acting.action} onClose={() => setActing(null)} />}
      {naming && <NameDialog flag={naming.flag} as={naming.as} onClose={() => setNaming(null)} />}
    </>
  );
}

const URGENCY = {
  act_now: { label: "Act now", variant: "destructive" },
  this_week: { label: "This week", variant: "warning" },
  watch: { label: "Watch", variant: "muted" },
} as const;

/** The AI's reading of a finding (reporting/explain.py): likely causes and next steps, kept until asked again. */
function AiReading({ flag }: { flag: WatchFlag }) {
  const can = useCan();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const ask = useMutation({
    mutationFn: () => api.post<FindingExplanation>(`/reports/watchlist/findings/${flag.finding_id}/explain`),
    onSuccess: () => {
      setOpen(true);
      qc.invalidateQueries({ queryKey: ["report-watchlist"] });
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not explain it"),
  });
  const e = ask.data ?? flag.explanation;
  if (!can("reports.financial")) return null;
  if (!e) {
    return (
      <Button size="sm" variant="ghost" className="mt-2 -ml-2" loading={ask.isPending} onClick={() => ask.mutate()}>
        {!ask.isPending && <Sparkles className="text-primary" />} Explain with AI
      </Button>
    );
  }
  const u = URGENCY[e.urgency];
  return (
    <div className="mt-2 rounded-md border border-primary/20 bg-primary/5 px-3 py-2 text-sm">
      <button type="button" className="flex w-full items-start gap-2 text-left" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Sparkles className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden />
        <span className="min-w-0 flex-1">{e.summary}</span>
        <Badge variant={u.variant}>{u.label}</Badge>
      </button>
      {open && (
        <div className="mt-2 flex flex-col gap-2 pl-6">
          {e.likely_causes.length > 0 && (
            <div>
              <p className="text-xs font-semibold text-muted-foreground">Likely causes</p>
              <ul className="flex flex-col gap-1">
                {e.likely_causes.map((c, i) => (
                  <li key={i}>
                    {c.cause} <span className="text-xs text-muted-foreground">({c.likelihood})</span>
                    {c.evidence && <span className="block text-xs text-muted-foreground">{c.evidence}</span>}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {e.next_steps.length > 0 && (
            <div>
              <p className="text-xs font-semibold text-muted-foreground">Next steps</p>
              <ol className="list-decimal pl-5">{e.next_steps.map((x, i) => <li key={i}>{x}</li>)}</ol>
            </div>
          )}
          {e.questions.length > 0 && (
            <div>
              <p className="text-xs font-semibold text-muted-foreground">Questions to ask</p>
              <ul className="list-disc pl-5">{e.questions.map((x, i) => <li key={i}>{x}</li>)}</ul>
            </div>
          )}
          <p className="flex items-center gap-2 text-xs text-muted-foreground">
            Explained {formatDateTime(e.explained_at)}. The AI can be wrong: check before acting.
            <button type="button" className="text-primary hover:underline disabled:opacity-50" disabled={ask.isPending} onClick={() => ask.mutate()}>
              {ask.isPending ? "Explaining…" : "Explain again"}
            </button>
          </p>
          {flag.finding_id && <AiFeedback feature="watchlist_explain" subjectId={flag.finding_id} model={e.model} promptVersion={e.prompt_version} />}
        </div>
      )}
    </div>
  );
}

/** A name in weekly reports that isn't a customer: part of a project (it becomes one of the project's other names), or
 * not a client at all. Either way the same name isn't flagged again, for anyone. */
function NameDialog({ flag, as, onClose }: { flag: WatchFlag; as: "project" | "not_client"; onClose: () => void }) {
  const qc = useQueryClient();
  const name = flag.subject.split(" · ").slice(1).join(" · ") || flag.subject;
  const projects = useProjects(as === "project");
  const [projectId, setProjectId] = useState("");
  const [note, setNote] = useState("");
  const save = useMutation({
    mutationFn: () =>
      api.post(`/reports/watchlist/findings/${flag.finding_id}/name`, as === "project" ? { project_id: projectId, note } : { not_client: true, note }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["report-watchlist"] });
      qc.invalidateQueries({ queryKey: ["projects"] });
      toast.success(as === "project" ? `${name} is now one of the project's other names` : `${name} won't be flagged again`);
      onClose();
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not save"),
  });
  const active = (projects.data ?? []).filter((p) => p.status !== "cancelled");
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{as === "project" ? `${name} is part of a project` : `${name} isn't a client`}</DialogTitle>
          <DialogDescription>
            {as === "project"
              ? `${name} is added to the project's "Also known as" names (you can change them on the project), so weekly reports naming it count as work on that project.`
              : `${name} is set aside as not a client: a person, a partner or a platform. It won't be flagged again, and the AI is told when it reads reports.`}
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-4">
          {as === "project" && (
            <FormField id="name_project" label="Project" required>
              <Select id="name_project" value={projectId} onChange={(e) => setProjectId(e.target.value)}>
                <option value="">Choose…</option>
                {active.map((p) => <option key={p.id} value={p.id}>{p.name}{p.customer_name ? ` (${p.customer_name})` : ""}</option>)}
              </Select>
            </FormField>
          )}
          <FormField id="name_note" label="Note" hint="Optional; shown with the finding.">
            <Textarea id="name_note" rows={2} value={note} onChange={(e) => setNote(e.target.value)}
              placeholder={as === "project" ? "e.g. EDF is Calisen's client; the demo was for them" : "e.g. Donald runs the Outlier account"} />
          </FormField>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button loading={save.isPending} disabled={as === "project" && !projectId} onClick={() => save.mutate()}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Names set aside as not clients: taken off the list, they're flagged again when they come up. */
function NotClients() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["report-watchlist", "not-clients"], queryFn: () => api.get<NotClient[]>("/reports/watchlist/not-clients") });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/reports/watchlist/not-clients/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["report-watchlist"] }),
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not remove"),
  });
  if (!q.data?.length) return null;
  return (
    <Card className="mt-6">
      <CardContent className="py-4">
        <p className="text-sm font-medium">Names set aside as not clients ({q.data.length})</p>
        <p className="mb-3 text-xs text-muted-foreground">Weekly reports naming these aren&apos;t flagged. Remove one to have it flagged again.</p>
        <ul className="flex flex-wrap gap-2">
          {q.data.map((n) => (
            <li key={n.id} className="flex items-center gap-1 rounded-full border px-3 py-1 text-sm" title={n.note ?? undefined}>
              {n.name}
              <button type="button" className="text-muted-foreground hover:text-destructive" aria-label={`Flag ${n.name} again`} onClick={() => remove.mutate(n.id)}>
                <X className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

/** Set a finding aside: seen (with what you found out) or snoozed for a while. It comes back if it gets worse. */
function ActDialog({ flag, action, onClose }: { flag: WatchFlag; action: "seen" | "snooze"; onClose: () => void }) {
  const qc = useQueryClient();
  const [note, setNote] = useState(flag.note ?? "");
  const [days, setDays] = useState(30);
  const seenLabel = flag.kind === "income" ? "Explained" : "Mark seen";
  const save = useMutation({
    mutationFn: () => api.post(`/reports/watchlist/findings/${flag.finding_id}`, { action, note, days: action === "snooze" ? days : undefined }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["report-watchlist"] });
      toast.success(action === "snooze" ? `Snoozed for ${days} days` : flag.kind === "income" ? "Marked as explained" : "Marked as seen");
      onClose();
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not save"),
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{action === "snooze" ? "Snooze" : seenLabel}: {flag.subject}</DialogTitle>
          <DialogDescription>
            {flag.title}. {action === "snooze" ? "It leaves the list until then, and comes back sooner if it gets worse." : "It leaves the list of things needing attention, and comes back if it gets worse."}
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-4">
          {action === "snooze" && (
            <FormField id="snooze_days" label="For">
              <Select id="snooze_days" value={days} onChange={(e) => setDays(Number(e.target.value))}>
                {[7, 14, 30, 60, 90].map((d) => <option key={d} value={d}>{d} days</option>)}
              </Select>
            </FormField>
          )}
          <FormField id="finding_note" label="Note" hint="What you found out; shown with the finding and in its history.">
            <Textarea id="finding_note" value={note} onChange={(e) => setNote(e.target.value)}
              placeholder={flag.kind === "income" ? "e.g. Customer pays at the end of the project; invoice sent Nov 3" : "e.g. Customer confirmed they now pay weekly"} />
          </FormField>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button loading={save.isPending} onClick={() => save.mutate()}>{action === "snooze" ? "Snooze" : seenLabel}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Findings whose usual and now are days between payments, not money. */
const inDays = (code: string) => code === "slowing" || code === "faster";

const STATUS: Record<string, { label: string; variant: "destructive" | "warning" | "muted" | "success" | "outline" }> = {
  lapsed: { label: "No income for 3 months", variant: "destructive" },
  late: { label: "Late", variant: "destructive" },
  slowing: { label: "Paying less often", variant: "warning" },
  dropping: { label: "Paying less", variant: "warning" },
  smaller: { label: "Smaller payments", variant: "warning" },
  small_payment: { label: "Small last payment", variant: "muted" },
  larger: { label: "Larger payments", variant: "muted" },
  faster: { label: "Paying more often", variant: "muted" },
  new: { label: "New", variant: "outline" },
  steady: { label: "Steady", variant: "success" },
};

function PatternTable({ rows, base, who, note }: { rows: Pattern[]; base: string; who: string; note: string }) {
  const table = useSort(rows, {
    name: (r) => r.name,
    status: (r) => STATUS[r.status]?.label ?? r.status,
    payments: (r) => r.payments,
    gap: (r) => r.usual_gap_days,
    amount: (r) => r.usual_amount,
    last_90: (r) => r.last_90,
    last: (r) => r.last_payment,
    next: (r) => r.next_expected,
  });
  if (rows.length === 0) return <EmptyState title={`No ${who.toLowerCase()}s to analyse yet`} />;
  const money = (v: string | null | undefined) => (v == null ? "—" : formatAmount(v));
  return (
    <Card className="overflow-x-auto">
      <p className="border-b px-4 py-3 text-sm text-muted-foreground">{note}</p>
      <Table>
        <THead>
          <TR>
            <SortTH sort={table.head("name")}>{who}</SortTH>
            <SortTH sort={table.head("status")}>Status</SortTH>
            <SortTH sort={table.head("payments")} className="text-right" title="Days with a payment">Payments</SortTH>
            <SortTH sort={table.head("gap")} className="text-right" title="Days between payments: usual, and the last 3">Gap (days)</SortTH>
            <SortTH sort={table.head("amount")} className="text-right" title="Usual payment, and the last 3">Payment ({base})</SortTH>
            <SortTH sort={table.head("last_90")} className="text-right" title="Received in the last 90 days, and the change from the 90 days before">Last 90 days</SortTH>
            <SortTH sort={table.head("last")}>Last paid</SortTH>
            <SortTH sort={table.head("next")}>Next expected</SortTH>
          </TR>
        </THead>
        <TBody>
          {table.rows.map((r) => {
            const st = STATUS[r.status] ?? { label: r.status, variant: "muted" as const };
            return (
              <TR key={r.subject_id}>
                <TD><Link href={r.href} className="font-medium hover:underline">{r.name}</Link></TD>
                <TD><Badge variant={st.variant}>{st.label}</Badge></TD>
                <TD className="tabular text-right">{r.payments}</TD>
                <TD className="tabular whitespace-nowrap text-right">
                  {r.usual_gap_days ?? "—"}
                  {r.recent_gap_days != null && r.recent_gap_days !== r.usual_gap_days && <span className="text-muted-foreground"> → {r.recent_gap_days}</span>}
                </TD>
                <TD className="tabular whitespace-nowrap text-right">
                  {money(r.usual_amount)}
                  {r.recent_amount != null && r.recent_amount !== r.usual_amount && <span className="text-muted-foreground"> → {money(r.recent_amount)}</span>}
                </TD>
                <TD className="tabular whitespace-nowrap text-right">
                  {money(r.last_90)}
                  {r.change_pct != null && (
                    <span className={cn("ml-1 text-xs", Number(r.change_pct) < 0 ? "text-destructive" : "text-success")}>
                      {Number(r.change_pct) > 0 ? "+" : ""}{r.change_pct}%
                    </span>
                  )}
                </TD>
                <TD className="whitespace-nowrap">{formatDate(r.last_payment)}</TD>
                <TD className={cn("whitespace-nowrap", r.days_late > 0 && "font-medium text-destructive")}>
                  {r.next_expected ? formatDate(r.next_expected) : "—"}
                  {r.days_late > 0 && <span className="block text-xs">{r.days_late} days late</span>}
                </TD>
              </TR>
            );
          })}
        </TBody>
      </Table>
    </Card>
  );
}
