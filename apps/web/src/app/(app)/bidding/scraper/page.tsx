"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, Copy, History, Play, RotateCcw, Square, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { PageControls } from "@/components/erp/data-table";
import { PageHeader } from "@/components/erp/page-header";
import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Checkbox, Input } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { useServerSortHead } from "@/lib/server-sort";
import type { JobScrapeLogEntry, JobScrapeOverview, JobScrapeRun, JobScrapeRunDetail, JobScrapeSettings, Page } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const STATUS: Record<JobScrapeRun["status"], { label: string; variant: "success" | "warning" | "muted" | "default" | "destructive" }> = {
  queued: { label: "Starting", variant: "warning" },
  running: { label: "Running", variant: "success" },
  done: { label: "Finished", variant: "default" },
  stopped: { label: "Stopped", variant: "muted" },
  failed: { label: "Failed", variant: "destructive" },
};
const LEVEL: Record<JobScrapeLogEntry["level"], { label: string; variant: "muted" | "warning" | "destructive" }> = {
  info: { label: "Info", variant: "muted" },
  warn: { label: "Problem", variant: "warning" },
  error: { label: "Error", variant: "destructive" },
};
const n = (x: unknown) => Number(x ?? 0).toLocaleString();
const active = (r: JobScrapeRun | null | undefined) => !!r && (r.status === "queued" || r.status === "running");

function took(r: JobScrapeRun) {
  if (!r.started_at) return "—";
  const end = r.finished_at ? new Date(r.finished_at) : new Date();
  const minutes = Math.max(0, Math.round((end.getTime() - new Date(r.started_at).getTime()) / 60000));
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

function StatusBadge({ run }: { run: JobScrapeRun }) {
  const s = STATUS[run.status];
  return <Badge variant={s.variant}>{run.stop_requested && run.status === "running" ? "Stopping" : s.label}</Badge>;
}

/** Each site: companies checked, jobs found, and the boards that are gone or didn't answer. */
function Progress({ run, names }: { run: JobScrapeRun; names: Record<string, string> }) {
  const rows = run.platforms.map((p) => ({ p, s: run.progress[p] ?? {} }));
  return (
    <Table>
      <THead>
        <TR>
          <TH>Site</TH>
          <TH style={{ width: "34%" }}>Companies checked</TH>
          <TH className="text-right">With jobs</TH>
          <TH className="text-right">Jobs</TH>
          <TH className="text-right" title="No answer, or an unexpected status">No answer</TH>
          <TH className="text-right" title="Their job board is gone (404 / 410): skipped for 12 hours, then checked again">Gone</TH>
        </TR>
      </THead>
      <TBody>
        {rows.map(({ p, s }) => {
          const total = Number(s.companies ?? 0);
          const pct = total ? Math.round((Number(s.checked ?? 0) / total) * 100) : s.done ? 100 : 0;
          return (
            <TR key={p}>
              <TD className="font-medium">
                {names[p] ?? p}
                {Number(s.resumed ?? 0) > 0 && <span className="block text-xs font-normal text-muted-foreground" title="Checked before the restart that interrupted this scrape">{n(s.resumed)} done before a restart</span>}
              </TD>
              <TD>
                <div className="flex items-center gap-2">
                  <div className="h-2 flex-1 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label={`${names[p] ?? p} progress`}>
                    <div className="h-full bg-primary transition-all" style={{ width: `${pct}%` }} />
                  </div>
                  <span className="tabular w-28 text-right text-xs text-muted-foreground">{s.companies === undefined ? "waiting" : `${n(s.checked)} / ${n(total)}`}</span>
                </div>
              </TD>
              <TD className="tabular text-right">{n(s.active)}</TD>
              <TD className="tabular text-right">{n(s.jobs)}</TD>
              <TD className="tabular text-right">{n(s.errors)}</TD>
              <TD className="tabular text-right">{n(s.newly_dead)}</TD>
            </TR>
          );
        })}
      </TBody>
    </Table>
  );
}

function Tabs({ run }: { run: JobScrapeRun }) {
  const tabs = Object.entries(run.tabs);
  if (!tabs.length) return <p className="p-4 text-sm text-muted-foreground">Nothing matched yet.</p>;
  return (
    <Table>
      <THead>
        <TR>
          <TH>Tab</TH>
          <TH className="text-right" title="Jobs that passed the tab's filters">Matched</TH>
          <TH className="text-right" title="New to the database">Saved</TH>
          {run.write_sheet && <TH className="text-right" title="New rows in the sheet's tab">To the sheet</TH>}
          <TH className="text-right" title="Copied from the sheet into the database on the tab's first run">Copied from the sheet</TH>
        </TR>
      </THead>
      <TBody>
        {tabs.map(([name, t]) => (
          <TR key={name}>
            <TD className="font-medium">{name}</TD>
            <TD className="tabular text-right">{n(t.matched)}</TD>
            <TD className="tabular text-right">{n(t.saved)}</TD>
            {run.write_sheet && <TD className="tabular text-right">{n(t.sheet)}</TD>}
            <TD className="tabular text-right text-muted-foreground">{t.imported ? n(t.imported) : "—"}</TD>
          </TR>
        ))}
      </TBody>
    </Table>
  );
}

type ProxyStat = { key: string; label: string; requests: number; blocked: number; failed: number; resting: string[] };

/** The proxies the scrape went through, in little space: totals, the few with problems, and every one on demand
 * (worst first, in a scrolling table). */
function Proxies({ run }: { run: JobScrapeRun }) {
  const [all, setAll] = useState(false);
  const stats: ProxyStat[] = run.proxies
    .map((p, i) => ({
      key: String(p.id ?? i),
      label: String(p.label),
      requests: Number(p.requests ?? 0),
      blocked: Number(p.blocked ?? 0),
      failed: Number(p.failed ?? 0),
      resting: (p.resting_for as string[] | undefined) ?? [],
    }))
    .sort((a, b) => b.blocked + b.failed - (a.blocked + a.failed) || b.resting.length - a.resting.length || b.requests - a.requests);
  const troubled = stats.filter((p) => p.blocked || p.failed || p.resting.length);
  const shown = all ? stats : troubled.slice(0, 5);
  const table = useSort(shown, {
    through: (p) => p.label,
    requests: (p) => p.requests,
    refused: (p) => p.blocked,
    failed: (p) => p.failed,
    resting: (p) => p.resting.length || null,
  });
  if (!stats.length) return <p className="rounded-md border p-4 text-sm text-muted-foreground">Not started yet.</p>;
  const sum = (k: "requests" | "blocked" | "failed") => stats.reduce((t, p) => t + p[k], 0);
  const resting = stats.filter((p) => p.resting.length).length;
  return (
    <div className="flex flex-col gap-2 rounded-md border p-3 text-sm">
      <p className="flex flex-wrap gap-x-3 gap-y-1">
        <span><strong className="tabular">{n(stats.length)}</strong> {stats.length === 1 ? "address" : "addresses"}</span>
        <span><strong className="tabular">{n(sum("requests"))}</strong> requests</span>
        <span title="A site refused a proxy (HTTP 403 / 429): it rested for that site and another took over" className={sum("blocked") ? "text-warning" : "text-muted-foreground"}>
          <strong className="tabular">{n(sum("blocked"))}</strong> refused
        </span>
        <span title="The proxy itself didn't carry the request" className={sum("failed") ? "text-destructive" : "text-muted-foreground"}>
          <strong className="tabular">{n(sum("failed"))}</strong> failed
        </span>
        {resting > 0 && <span className="text-warning"><strong className="tabular">{n(resting)}</strong> resting for a site now</span>}
      </p>
      {!all && troubled.length === 0 && <p className="text-xs text-muted-foreground">No proxy had a problem.</p>}
      {shown.length > 0 && (
        <>
          {!all && <p className="text-xs text-muted-foreground">With problems{troubled.length > shown.length ? ` (worst ${shown.length} of ${n(troubled.length)})` : ""}:</p>}
          <div className={`overflow-auto rounded-md border ${all ? "max-h-72" : ""}`}>
            <Table>
              <THead className="sticky top-0 bg-background">
                <TR>
                  <SortTH sort={table.head("through")}>Through</SortTH>
                  <SortTH sort={table.head("requests")} className="text-right">Requests</SortTH>
                  <SortTH sort={table.head("refused")} className="text-right">Refused</SortTH>
                  <SortTH sort={table.head("failed")} className="text-right">Failed</SortTH>
                  <SortTH sort={table.head("resting")}>Resting for</SortTH>
                </TR>
              </THead>
              <TBody>
                {table.rows.map((p) => (
                  <TR key={p.key}>
                    <TD className="max-w-40 truncate py-1.5 font-medium" title={p.label}>{p.label}</TD>
                    <TD className="tabular py-1.5 text-right">{n(p.requests)}</TD>
                    <TD className={`tabular py-1.5 text-right ${p.blocked ? "text-warning" : ""}`}>{n(p.blocked)}</TD>
                    <TD className={`tabular py-1.5 text-right ${p.failed ? "text-destructive" : ""}`}>{n(p.failed)}</TD>
                    <TD className="max-w-40 truncate py-1.5 text-xs text-muted-foreground" title={p.resting.join(", ")}>{p.resting.join(", ") || "—"}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </div>
        </>
      )}
      {stats.length > shown.length || all ? (
        <button type="button" className="self-start text-xs font-medium text-primary underline-offset-2 hover:underline" onClick={() => setAll(!all)} aria-expanded={all}>
          {all ? "Show only those with problems" : `Show all ${n(stats.length)}`}
        </button>
      ) : null}
    </div>
  );
}

function entryText(e: JobScrapeLogEntry) {
  const times = e.count > 1 ? ` (×${e.count}, last at ${e.at})` : "";
  return `[${e.at}] ${e.level.toUpperCase()} ${e.text}${times}${e.detail ? `\n  ${JSON.stringify(e.detail)}` : ""}`;
}

/** What the run did and every problem, newest first: the server's logs can't be read from the app. */
function Activity({ run }: { run: JobScrapeRun }) {
  const q = useQuery({
    queryKey: ["job-scrape", "runs", run.id],
    queryFn: () => api.get<JobScrapeRunDetail>(`/job-scrape/runs/${run.id}`),
    refetchInterval: active(run) ? 4000 : false,
  });
  const [onlyProblems, setOnlyProblems] = useState(false);
  const entries = (q.data?.log ?? []).filter((e) => !onlyProblems || e.level !== "info");
  const copy = async () => {
    const text = [`Job scrape ${run.id} (${run.status})`, ...entries.map(entryText)].join("\n");
    try {
      await navigator.clipboard.writeText(text);
      toast.success("Activity copied");
    } catch {
      toast.error("Could not copy");
    }
  };
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label className="flex items-center gap-2 text-sm">
          <Checkbox checked={onlyProblems} onChange={(e) => setOnlyProblems(e.target.checked)} /> Problems only
        </label>
        <Button size="sm" variant="outline" disabled={!entries.length} onClick={copy}><Copy /> Copy</Button>
      </div>
      <div className="max-h-96 overflow-y-auto rounded-md border" data-testid="scrape-activity">
        {q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : !q.data ? (
          <TableSkeleton rows={3} />
        ) : entries.length === 0 ? (
          <p className="p-4 text-sm text-muted-foreground">{onlyProblems ? "No problems." : "Nothing yet."}</p>
        ) : (
          <ul className="divide-y">
            {entries.map((e, i) => (
              <li key={`${e.at}-${i}`} className="flex flex-col gap-1 p-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant={LEVEL[e.level].variant}>{LEVEL[e.level].label}</Badge>
                  <span className="tabular text-xs text-muted-foreground">{formatDateTime(e.at)}</span>
                  {e.count > 1 && <span className="text-xs text-muted-foreground" title="The same thing this many times in a row; the time is the last one">×{e.count}</span>}
                </div>
                <p className="break-words">{e.text}</p>
                {e.detail && (
                  <details className="text-xs">
                    <summary className="cursor-pointer text-muted-foreground">Details</summary>
                    <pre className="mt-1 whitespace-pre-wrap break-all rounded bg-muted p-2 font-mono">{JSON.stringify(e.detail, null, 2)}</pre>
                  </details>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function RunCard({ run, title, names, canManage }: { run: JobScrapeRun; title: string; names: Record<string, string>; canManage: boolean }) {
  const qc = useQueryClient();
  const stop = useMutation({
    mutationFn: () => api.post<JobScrapeRun>(`/job-scrape/runs/${run.id}/stop`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["job-scrape"] });
      toast.success(run.status === "queued" ? "Scrape cancelled" : "Stopping: the jobs found so far are kept");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not stop it"),
  });
  const quiet = run.status === "running" && run.heartbeat_at && Date.now() - new Date(run.heartbeat_at).getTime() > 3 * 60_000;
  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
        <div>
          <CardTitle className="flex items-center gap-2">{title} <StatusBadge run={run} /></CardTitle>
          <CardDescription>
            {run.trigger === "schedule" ? "Started by the schedule" :`Started by ${run.started_by_name ?? "someone"}`} · {formatDateTime(run.created_at)} · {took(run)}
            {" · "}{run.platforms.map((p) => names[p] ?? p).join(", ")}
            {run.max_companies ? ` · first ${n(run.max_companies)} companies of each` : ""}
          </CardDescription>
        </div>
        {canManage && active(run) && !run.stop_requested && (
          <Button variant="outline" loading={stop.isPending} onClick={() => stop.mutate()}>{!stop.isPending && <Square />} Stop</Button>
        )}
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        {run.status === "queued" && (
          <p className="text-sm text-muted-foreground">Waiting for the scraper to pick it up (within seconds). If it stays here, the <code>scraper</code> service isn&apos;t running on the server.</p>
        )}
        {quiet && (
          <p className="flex items-start gap-2 rounded-md border border-warning bg-warning/10 p-3 text-sm">
            <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden /> The scraper hasn&apos;t reported for a few minutes. If the server restarted, the scrape starts again by itself.
          </p>
        )}
        {run.error && <p className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">{run.error}</p>}
        <p className="text-sm"><strong className="tabular">{n(run.saved)}</strong> new jobs saved{run.problems > 0 && <> · <span className="text-warning">{n(run.problems)} problems</span> (see Activity)</>}</p>
        <section aria-label="Sites"><h3 className="mb-2 text-sm font-semibold">Sites</h3><div className="overflow-x-auto rounded-md border"><Progress run={run} names={names} /></div></section>
        <div className="grid gap-5 xl:grid-cols-2">
          <section aria-label="Tabs"><h3 className="mb-2 text-sm font-semibold">Tabs</h3><div className="overflow-x-auto rounded-md border"><Tabs run={run} /></div></section>
          <section aria-label="Proxies"><h3 className="mb-2 text-sm font-semibold">Proxies</h3><Proxies run={run} /></section>
        </div>
        <section aria-label="Activity"><h3 className="mb-2 text-sm font-semibold">Activity</h3><Activity run={run} /></section>
      </CardContent>
    </Card>
  );
}

function SettingsCard({ o }: { o: JobScrapeOverview }) {
  const qc = useQueryClient();
  const [s, setS] = useState<JobScrapeSettings>(o.settings);
  const [limit, setLimit] = useState(o.settings.max_companies ? String(o.settings.max_companies) : "");
  const [forgetting, setForgetting] = useState(false);
  useEffect(() => {
    setS(o.settings);
    setLimit(o.settings.max_companies ? String(o.settings.max_companies) : "");
  }, [o.settings]);
  const save = useMutation({
    mutationFn: () =>
      api.put<JobScrapeSettings>("/job-scrape/settings", {
        version: s.version,
        scheduled: s.scheduled,
        every_hours: s.every_hours,
        platforms: s.platforms,
        max_companies: limit.trim() ? Number(limit) : null,
        write_sheet: s.write_sheet,
        use_direct: s.use_direct,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["job-scrape"] });
      toast.success("Saved: the next scrape uses these");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.errors[0]?.message ?? err.message : "Could not save"),
  });
  const forget = useMutation({
    mutationFn: () => api.post<{ forgotten: number }>("/job-scrape/dead-companies/forget"),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["job-scrape"] });
      toast.success(`${n(r.forgotten)} companies will be checked again on the next scrape`);
    },
  });
  const toggle = (p: string) => setS((x) => ({ ...x, platforms: x.platforms.includes(p) ? x.platforms.filter((y) => y !== p) : [...x.platforms, p] }));
  const dead = o.platforms.reduce((sum, p) => sum + p.dead, 0);
  const companies = o.platforms.filter((p) => s.platforms.includes(p.key) && !p.feed).reduce((sum, p) => sum + p.companies - p.dead, 0);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Settings</CardTitle>
        <CardDescription>Which job sites are crawled, and when. Each site&apos;s companies are checked one by one; a full crawl of many sites takes hours.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5 text-sm">
        <fieldset>
          <legend className="mb-2 font-medium">Job sites</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {o.platforms.map((p) => (
              <label key={p.key} className="flex items-center gap-2">
                <Checkbox checked={s.platforms.includes(p.key)} onChange={() => toggle(p.key)} />
                <span>{p.name}</span>
                <span className="text-xs text-muted-foreground">{p.feed ? "one feed with every company's jobs" : `${n(p.companies)} companies${p.dead ? `, ${n(p.dead)} gone` : ""}`}</span>
              </label>
            ))}
          </div>
          <p className="mt-2 text-xs text-muted-foreground">About {n(limit.trim() ? Math.min(companies, Number(limit) * s.platforms.length) : companies)} companies to check per scrape.</p>
        </fieldset>
        <div className="flex flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-2"><Checkbox checked={s.scheduled} onChange={(e) => setS({ ...s, scheduled: e.target.checked })} /> Start a new scrape every</label>
            <Input
              aria-label="Hours between scrapes"
              className="h-8 w-20"
              type="number"
              min={1}
              max={168}
              value={s.every_hours}
              disabled={!s.scheduled}
              onChange={(e) => setS({ ...s, every_hours: Math.min(168, Math.max(1, Number(e.target.value) || 1)) })}
            />
            <span>hours</span>
          </div>
          <span className="text-xs text-muted-foreground">Counted from when the last scrape started, by hand or by the schedule. One still going at that time is left to finish; the next starts right after it.</span>
        </div>
        <label className="flex flex-col gap-1">
          <span className="font-medium">Companies per site</span>
          <Input className="w-40" inputMode="numeric" placeholder="All" value={limit} onChange={(e) => setLimit(e.target.value.replace(/\D/g, ""))} />
          <span className="text-xs text-muted-foreground">Leave empty for all. A small number makes a quick test run.</span>
        </label>
        <label className="flex items-start gap-2">
          <Checkbox className="mt-0.5" checked={s.write_sheet} onChange={(e) => setS({ ...s, write_sheet: e.target.checked })} />
          <span>
            Write new jobs to the job-list sheet too
            {!o.sheet_configured && <span className="block text-xs text-warning">The job-list sheet isn&apos;t connected: set it under <Link href="/bidding/sheets" className="underline">BidBot &amp; Settings</Link>.</span>}
          </span>
        </label>
        <div>
          <label className="flex items-start gap-2">
            <Checkbox className="mt-0.5" checked={s.use_direct} onChange={(e) => setS({ ...s, use_direct: e.target.checked })} />
            <span>Use the server&apos;s own address too, next to the proxies</span>
          </label>
          <p className="mt-1 text-xs text-muted-foreground">
            {o.proxies
              ? `${o.proxies} prox${o.proxies === 1 ? "y" : "ies"} saved under `
              : "No proxies saved: every site is reached from the server's own address. Add them under "}
            <Link href="/github/proxies" className="underline">GitHub → Proxies</Link>. Requests take turns between them; a proxy a site refuses rests for that site and the next one takes over.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button loading={save.isPending} disabled={!s.platforms.length} onClick={() => save.mutate()}>Save</Button>
          {dead > 0 && <Button variant="outline" onClick={() => setForgetting(true)}><RotateCcw /> Check {n(dead)} gone companies again</Button>}
        </div>
      </CardContent>
      <ConfirmDialog
        open={forgetting}
        onOpenChange={setForgetting}
        title="Check the gone companies again?"
        description="Companies whose job board was gone (404 / 410) are skipped for 12 hours, then checked again by themselves. This makes the next scrape check them all now."
        confirmLabel="Check them again"
        onConfirm={() => forget.mutateAsync()}
      />
    </Card>
  );
}

function RunsHistory({ names }: { names: Record<string, string> }) {
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<JobScrapeRun | null>(null);
  const sort = useServerSortHead<"started" | "by" | "status" | "took">(() => setPage(1));
  const runs = useQuery({
    queryKey: ["job-scrape", "history", page, sort.params],
    queryFn: () =>
      api.get<Page<JobScrapeRun>>("/job-scrape/runs", { page, page_size: 10, ...sort.params }),
  });
  const r = runs.data;
  if (!r || r.total === 0) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2"><History className="size-4" aria-hidden /> Past scrapes</CardTitle>
      </CardHeader>
      <CardContent className="p-0">
        <Table>
          <THead>
            <TR><SortTH sort={sort.head("started", true)}>Started</SortTH><SortTH sort={sort.head("by")}>By</SortTH><SortTH sort={sort.head("status")}>Status</SortTH><TH>Sites</TH><TH className="text-right">Saved</TH><TH className="text-right">Problems</TH><SortTH sort={sort.head("took", true)}>Took</SortTH><TH /></TR>
          </THead>
          <TBody>
            {r.items.map((x) => (
              <TR key={x.id}>
                <TD className="whitespace-nowrap">{formatDateTime(x.created_at)}</TD>
                <TD>{x.trigger === "schedule" ? "Schedule" : x.started_by_name ?? "—"}</TD>
                <TD><StatusBadge run={x} /></TD>
                <TD className="text-xs text-muted-foreground">{x.platforms.map((p) => names[p] ?? p).join(", ")}</TD>
                <TD className="tabular text-right">{n(x.saved)}</TD>
                <TD className="tabular text-right">{x.problems ? n(x.problems) : "—"}</TD>
                <TD className="whitespace-nowrap">{took(x)}</TD>
                <TD className="text-right"><Button size="sm" variant="ghost" onClick={() => setOpen(x)}>Details</Button></TD>
              </TR>
            ))}
          </TBody>
        </Table>
        <PageControls lastPage={Math.max(1, Math.ceil(r.total / 10))} pagination={{ page, pageSize: 10, total: r.total, noun: r.total === 1 ? "scrape" : "scrapes", onPageChange: setPage }} />
      </CardContent>
      <Dialog open={!!open} onOpenChange={(v) => !v && setOpen(null)}>
        <DialogContent wide className="max-h-[90vh] overflow-y-auto sm:max-w-5xl">
          <DialogHeader>
            <DialogTitle>Scrape of {open ? formatDateTime(open.created_at) : ""}</DialogTitle>
            <DialogDescription>Its sites, tabs, proxies and activity.</DialogDescription>
          </DialogHeader>
          {open && <RunCard run={open} title="Scrape" names={names} canManage={false} />}
        </DialogContent>
      </Dialog>
    </Card>
  );
}

/** Bidding → Job Scraper: the ERP crawls the job sites' boards itself, through the saved proxies, into the job list
 * (the database) and the job-list sheet. */
export default function JobScraperPage() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["job-scrape", "overview"],
    queryFn: () => api.get<JobScrapeOverview>("/job-scrape/overview"),
    refetchInterval: (query) => (active(query.state.data?.current) ? 3000 : 30_000),
  });
  const start = useMutation({
    mutationFn: () => api.post<JobScrapeRun>("/job-scrape/runs"),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["job-scrape"] });
      toast.success("Scrape started");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not start it"),
  });
  const o = q.data;
  const names = Object.fromEntries((o?.platforms ?? []).map((p) => [p.key, p.name]));
  const shown = o?.current ?? o?.latest;
  return (
    <>
      <PageHeader
        title="Job scraper"
        description={
          <>
            Crawls the job sites&apos; boards company by company and keeps the developer jobs, by region and role, in the <Link href="/bidding/jobs" className="underline">Job list</Link> and the job-list sheet.
            {o ? ` Jobs are kept ${o.keep_days} days after they're first seen.` : ""}
          </>
        }
        actions={
          o?.can_manage && (
            <Button loading={start.isPending} disabled={active(o.current) || !o.settings.platforms.length} onClick={() => start.mutate()}>
              {!start.isPending && <Play />} Run now
            </Button>
          )
        }
      />
      {q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !o ? (
        <TableSkeleton />
      ) : (
        <div className="flex flex-col gap-6">
          {o.settings.scheduled && o.next_scheduled_at && (
            <p className="flex items-center gap-2 text-sm text-muted-foreground">
              <CalendarClock className="size-4" aria-hidden /> Runs every {o.settings.every_hours === 1 ? "hour" : `${o.settings.every_hours} hours`}.{" "}
              {new Date(o.next_scheduled_at) > new Date()
                ? `Next scrape: ${formatDateTime(o.next_scheduled_at)}.`
                : o.current
                  ? "The next one starts as soon as this one ends."
                  : "The next one starts within a minute."}
            </p>
          )}
          {shown ? (
            <RunCard run={shown} title={o.current ? "Current scrape" : "Last scrape"} names={names} canManage={o.can_manage} />
          ) : (
            <Card><CardContent className="p-6 text-sm text-muted-foreground">No scrape yet.{o.can_manage ? " Choose the sites below, then Run now." : ""}</CardContent></Card>
          )}
          <div className="grid gap-6 xl:grid-cols-2">
            {o.can_manage && <SettingsCard o={o} />}
            <Card>
              <CardHeader>
                <CardTitle>Saved jobs</CardTitle>
                <CardDescription>{n(o.jobs)} jobs in the job list, by tab. The same job can be in several tabs (a plain &quot;Remote&quot; job goes to every region).</CardDescription>
              </CardHeader>
              <CardContent className="p-0">
                <Table>
                  <THead><TR><TH>Tab</TH><TH className="text-right">Jobs</TH></TR></THead>
                  <TBody>
                    {o.tabs.map((t) => (
                      <TR key={t.name}><TD>{t.name}</TD><TD className="tabular text-right">{n(t.jobs)}</TD></TR>
                    ))}
                  </TBody>
                </Table>
              </CardContent>
            </Card>
          </div>
          <RunsHistory names={names} />
        </div>
      )}
    </>
  );
}
