"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, History, Pause, Play, Search, Settings2, TriangleAlert, Users } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, Textarea } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { tokensNotice } from "@/lib/github-tokens";
import type { DevDuplicateCheck, DevSearchEstimate, DevSearchesToday, DevSearchLogEntry, DevSearchRun, GithubSettings, Page, SharedGithubToken } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

// The lists the GitHub User Collector script started from; edit them before starting.
const DEFAULT_LOCATIONS = ["New Hampshire", "New Jersey", "New Mexico", "New York", "North Carolina", "North Dakota", "Ohio", "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island", "South Carolina", "South Dakota", "Tennessee", "Texas", "Utah", "Vermont", "Virginia", "Washington", "West Virginia", "Wisconsin", "Wyoming"];
const DEFAULT_KEYWORDS = ["javascript", "typescript", "python", "java", "golang", "rust", "cpp", "csharp", "php", "ruby", "kotlin", "swift", "scala", "elixir", "react", "angular", "vue", "nodejs", "nextjs", "django", "flask", "fastapi", "spring", "laravel", "rails", "dotnet", "flutter", "android", "ios", "devops", "kubernetes", "docker", "aws", "azure", "gcp", "terraform", "postgresql", "mongodb", "data engineer", "machine learning", "llm", "ai", "blockchain", "solidity", "fullstack", "backend", "frontend", "software engineer", "web developer"];

const STATUS: Record<string, { label: string; variant: "success" | "warning" | "muted" | "default" }> = {
  running: { label: "In progress", variant: "success" },
  paused: { label: "Paused", variant: "warning" },
  stopped: { label: "Stopped", variant: "muted" },
  done: { label: "Finished", variant: "default" },
};
const active = (r: DevSearchRun | undefined) => !!r && (r.status === "running" || r.status === "paused");
const lines = (text: string) => text.split("\n").map((l) => l.trim()).filter(Boolean);

function StatusBadge({ run }: { run: DevSearchRun }) {
  const s = STATUS[run.status] ?? { label: run.status, variant: "muted" as const };
  return <Badge variant={s.variant}>{s.label}</Badge>;
}

function useRunAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action }: { id: string; action: "stop" | "resume" }) => api.post<DevSearchRun>(`/dev-search/runs/${id}/${action}`),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["dev-search"] });
      toast.success(r.status === "stopped" ? "Search stopped" : "Search resumed");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not do that"),
  });
}

const LEVEL: Record<DevSearchLogEntry["level"], { label: string; variant: "muted" | "warning" | "destructive" }> = {
  info: { label: "Info", variant: "muted" },
  warn: { label: "Problem", variant: "warning" },
  error: { label: "Error", variant: "destructive" },
};

/** One entry as plain text, for pasting into a message to whoever looks into it. */
function entryText(e: DevSearchLogEntry) {
  const times = e.count > 1 ? ` (×${e.count}, last at ${e.at})` : "";
  return `[${e.at}] ${e.level.toUpperCase()} ${e.text}${times}${e.detail ? `\n  ${JSON.stringify(e.detail)}` : ""}`;
}

/** What a search did and what went wrong (GitHub's answers, errors), newest first: the server's logs can't be read
 * from the app, so this is where problems are looked into. */
function RunActivity({ run, open, onOpenChange }: { run: DevSearchRun; open: boolean; onOpenChange: (open: boolean) => void }) {
  const q = useQuery({
    queryKey: ["dev-search", "runs", run.id, "log"],
    queryFn: () => api.get<DevSearchLogEntry[]>(`/dev-search/runs/${run.id}/log`),
    enabled: open,
    refetchInterval: open && active(run) ? 5000 : false,
  });
  const [onlyProblems, setOnlyProblems] = useState(false);
  const entries = (q.data ?? []).filter((e) => !onlyProblems || e.level !== "info");
  const copy = async () => {
    const text = [`Search ${run.id} (${run.status}) by ${run.user_name}`, ...entries.map(entryText)].join("\n");
    try {
      await navigator.clipboard.writeText(text);
      toast.success("Activity copied");
    } catch {
      toast.error("Could not copy");
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide>
        <DialogHeader>
          <DialogTitle>Search activity</DialogTitle>
          <DialogDescription>
            What this search did and every problem it met, newest first, with GitHub&apos;s answer. Copy it to send to whoever looks into a problem.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={onlyProblems} onChange={(e) => setOnlyProblems(e.target.checked)} /> Problems only
          </label>
          <Button size="sm" variant="outline" disabled={!entries.length} onClick={copy}><Copy /> Copy</Button>
        </div>
        <div className="max-h-[60vh] overflow-y-auto rounded-md border" data-testid="search-activity">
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
                    <span className="text-xs text-muted-foreground tabular">{formatDateTime(e.at)}</span>
                    {e.count > 1 && <span className="text-xs text-muted-foreground" title="The same thing happened this many times in a row; the time is the last one">×{e.count}</span>}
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
      </DialogContent>
    </Dialog>
  );
}

/** The search being worked on (or the latest one): where it is, what it found, Stop / Resume. */
function CurrentRun({ run }: { run: DevSearchRun }) {
  const act = useRunAction();
  const [activity, setActivity] = useState(false);
  const pct = run.searches_total ? Math.round((run.searches_done / run.searches_total) * 100) : 0;
  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
        <div>
          <CardTitle className="flex items-center gap-2">Current search <StatusBadge run={run} /></CardTitle>
          <CardDescription>
            Started {formatDateTime(run.created_at)}
            {run.finished_at && ` · finished ${formatDateTime(run.finished_at)}`} · by {run.user_name}
          </CardDescription>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => setActivity(true)}><History /> Activity</Button>
          {active(run) ? (
            <Button variant="outline" disabled={act.isPending} onClick={() => act.mutate({ id: run.id, action: "stop" })}><Pause /> Stop</Button>
          ) : run.status === "stopped" ? (
            <Button disabled={act.isPending} onClick={() => act.mutate({ id: run.id, action: "resume" })}><Play /> Resume</Button>
          ) : null}
        </div>
        <RunActivity run={run} open={activity} onOpenChange={setActivity} />
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {run.stale && (
          <p className="flex items-start gap-2 rounded-md border border-warning bg-warning/10 p-3 text-sm">
            <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
            Nothing has happened for a few minutes. Searches are run by the background worker: check that it is running.
          </p>
        )}
        {run.note && run.status !== "done" && (
          <p className="text-sm text-muted-foreground">
            {run.note}{run.status === "paused" && run.resume_at && ` (${formatDateTime(run.resume_at)})`}
            {run.status === "paused" && <> · <button type="button" className="underline underline-offset-2" onClick={() => setActivity(true)}>See what happened</button></>}
          </p>
        )}
        <div>
          <div className="mb-1 flex justify-between text-sm">
            <span>{run.searches_done} of {run.searches_total} searches (location × skill)</span>
            <span className="tabular text-muted-foreground">{pct}%</span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label="Search progress">
            <div className="h-full bg-primary transition-all" style={{ width: `${pct}%` }} />
          </div>
        </div>
        <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
          <div><dt className="text-muted-foreground">Now on</dt><dd className="font-medium">{run.current_location ? `${run.current_location} · ${run.current_keyword}` : "—"}</dd></div>
          <div><dt className="text-muted-foreground">Users checked</dt><dd className="font-medium tabular">{run.checked.toLocaleString()}</dd></div>
          <div><dt className="text-muted-foreground">Saved (with email)</dt><dd className="font-medium tabular">{run.saved.toLocaleString()}</dd></div>
          <div><dt className="text-muted-foreground">Without email</dt><dd className="font-medium tabular" title="Looked up but not saved: no email on their profile">{(run.checked - run.saved).toLocaleString()}</dd></div>
        </dl>
        <p className="text-xs text-muted-foreground">
          Last activity: {run.last_activity_at ? formatDateTime(run.last_activity_at) : "not started yet"}
          {run.queued > 0 && ` · ${run.queued} users from the last results page still to check`}
        </p>
      </CardContent>
    </Card>
  );
}

/** Start a search with new conditions. The one in progress, if any, stops (and can be resumed later). */
function NewRun({ latest }: { latest: DevSearchRun | undefined }) {
  const qc = useQueryClient();
  const [locations, setLocations] = useState("");
  const [keywords, setKeywords] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  useEffect(() => {
    setLocations((latest?.locations ?? DEFAULT_LOCATIONS).join("\n"));
    setKeywords((latest?.keywords ?? DEFAULT_KEYWORDS).join("\n"));
  }, [latest?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  // Set when the same conditions were already searched: what ran, for the confirmation.
  const [duplicate, setDuplicate] = useState<DevDuplicateCheck | null>(null);
  const body = () => ({ locations: lines(locations), keywords: lines(keywords) });
  const today = useQuery({
    queryKey: ["dev-search", "searches-today"],
    queryFn: () => api.get<DevSearchesToday>("/dev-search/searches-today"),
    refetchInterval: 60_000,
  });
  const usedUp = today.data?.left === 0;
  const [limitOpen, setLimitOpen] = useState(false);
  // How long it would take with the GitHub tokens there are, worked out a moment after typing stops.
  const [terms, setTerms] = useState(body);
  useEffect(() => {
    const t = setTimeout(() => setTerms(body()), 400);
    return () => clearTimeout(t);
  }, [locations, keywords]); // eslint-disable-line react-hooks/exhaustive-deps
  const estimate = useQuery({
    queryKey: ["dev-search", "estimate", terms],
    queryFn: () => api.post<DevSearchEstimate>("/dev-search/runs/estimate", terms),
    enabled: terms.locations.length > 0 && terms.keywords.length > 0,
    placeholderData: keepPreviousData,
  });
  const size = estimate.data;
  const tooBig = size?.verdict === "too_big";
  // A search of several hours starts only once confirmed; kept for the duplicate question that may follow.
  const [longOpen, setLongOpen] = useState(false);
  const [longConfirmed, setLongConfirmed] = useState(false);
  const start = useMutation({
    mutationFn: ({ duplicate, long }: { duplicate: boolean; long: boolean }) =>
      api.post<DevSearchRun>("/dev-search/runs", { ...body(), confirm_duplicate: duplicate, confirm_long: long }),
    onSuccess: () => {
      setErrors({});
      setDuplicate(null);
      setLongOpen(false);
      setLongConfirmed(false);
      qc.invalidateQueries({ queryKey: ["dev-search"] });
      toast.success("Search started");
    },
    onError: async (err, vars) => {
      if (err instanceof ApiError && err.code === "long_search") {
        setLongOpen(true);
        return;
      }
      if (err instanceof ApiError && err.code === "search_too_big") qc.invalidateQueries({ queryKey: ["dev-search", "estimate"] });
      if (err instanceof ApiError && err.code === "duplicate_search") {
        setLongConfirmed(vars.long);
        setLongOpen(false);
        try {
          setDuplicate(await api.post<DevDuplicateCheck>("/dev-search/runs/check", body()));
        } catch {
          setDuplicate({ same: [], already_searched: 0, total: 0 });
        }
        return;
      }
      if (err instanceof ApiError && err.code === "daily_search_limit") qc.invalidateQueries({ queryKey: ["dev-search", "searches-today"] });
      if (err instanceof ApiError) setErrors(err.fieldErrors());
      toast.error(err instanceof ApiError ? err.message : "Could not start it");
    },
  });
  const n = lines(locations).length * lines(keywords).length;
  return (
    <Card>
      <CardHeader>
        <CardTitle>New search</CardTitle>
        <CardDescription>
          One location or skill per line. Every location is searched with every skill, up to 1,000 GitHub users each.
          {active(latest) && " Starting it stops the search in progress; you can resume that one later."}
        </CardDescription>
        {today.data && (
          <div className="mt-2 flex flex-wrap items-start gap-2">
            {usedUp ? (
              <p role="alert" className="flex flex-1 items-start gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-amber-700 dark:text-amber-400">
                <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
                <span>
                  All {today.data.limit} of today&apos;s searches have been started (the limit is for everyone together, so GitHub isn&apos;t searched too often).
                  {" "}New searches can start again {formatDateTime(today.data.resets_at)}. A stopped search can still be resumed.
                </span>
              </p>
            ) : (
              <p className="py-1.5 text-sm text-muted-foreground">
                {today.data.limit === null
                  ? `${today.data.used} searches started today; no daily limit.`
                  : `${today.data.used} of ${today.data.limit} searches started today, everyone together; ${today.data.left} left.`}
              </p>
            )}
            <Button size="sm" variant="outline" onClick={() => setLimitOpen(true)} title="How many new searches may be started per day"><Settings2 /> Daily limit</Button>
          </div>
        )}
      </CardHeader>
      <CardContent>
        <form
          className="flex flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (size?.verdict === "long") setLongOpen(true);
            else start.mutate({ duplicate: false, long: false });
          }}
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField id="locations" label="Locations" error={errors.locations} hint={`${lines(locations).length} locations`}>
              <Textarea id="locations" rows={8} value={locations} onChange={(e) => setLocations(e.target.value)} />
            </FormField>
            <FormField id="keywords" label="Skills / keywords" error={errors.keywords} hint={`${lines(keywords).length} skills`}>
              <Textarea id="keywords" rows={8} value={keywords} onChange={(e) => setKeywords(e.target.value)} />
            </FormField>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={start.isPending || n === 0 || usedUp || tooBig}><Search /> Start search</Button>
            <span className="text-sm text-muted-foreground" data-testid="search-size">
              {n.toLocaleString()} searches
              {size && n > 0 && ` · about ${size.users.toLocaleString()} GitHub users to look up · ${size.duration}`}
            </span>
          </div>
          {size && n > 0 && size.verdict !== "ok" && (
            <p
              role="alert"
              className={
                tooBig
                  ? "flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive"
                  : "flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-amber-700 dark:text-amber-400"
              }
            >
              <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
              <span>
                {tooBig ? "Too big to start: " : "This will take a long time: "}
                {size.searches.toLocaleString()} searches (locations × skills) mean looking up about {size.users.toLocaleString()} GitHub users,{" "}
                {size.duration} with {size.accounts === 0 ? "no working GitHub token yet" : `${size.accounts} GitHub account${size.accounts === 1 ? "" : "s"}`}
                {size.searches > size.new_searches && ` (${(size.searches - size.new_searches).toLocaleString()} already searched, so skipped quickly)`}.{" "}
                {tooBig ? (
                  <>
                    A search must fit in {size.max_hours} hours so it doesn&apos;t hold up everyone else&apos;s. Use fewer locations or skills, split it into
                    smaller searches, or add tokens from other GitHub accounts under <Link href="/github/tokens" className="underline">Tokens</Link>.
                  </>
                ) : (
                  "You'll be asked to confirm before it starts."
                )}
              </span>
            </p>
          )}
        </form>
      </CardContent>
      <DailyLimitDialog open={limitOpen} onClose={() => setLimitOpen(false)} />
      <DuplicateDialog check={duplicate} pending={start.isPending} onCancel={() => setDuplicate(null)} onConfirm={() => start.mutate({ duplicate: true, long: longConfirmed })} />
      <Dialog open={longOpen} onOpenChange={(open) => !open && setLongOpen(false)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>This search will take a long time</DialogTitle>
            <DialogDescription>
              {size
                ? `About ${size.users.toLocaleString()} GitHub users to look up: ${size.duration}, and other searches share the same tokens meanwhile. Fewer locations or skills finish sooner.`
                : "It will take several hours, and other searches share the same tokens meanwhile."}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setLongOpen(false)}>Cancel</Button>
            <Button disabled={start.isPending} onClick={() => start.mutate({ duplicate: false, long: true })}><Search /> Start anyway</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}

/** Daily limit: how many new searches may be started per day, everyone together. Anyone with GitHub access sets it. */
function DailyLimitDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["dev-search", "settings"], queryFn: () => api.get<GithubSettings>("/dev-search/settings"), enabled: open });
  const [perDay, setPerDay] = useState("");
  useEffect(() => {
    if (open && q.data) setPerDay(q.data.searches_per_day);
  }, [open, q.data]);
  const save = useMutation({
    mutationFn: () => api.put<GithubSettings>("/dev-search/settings", { searches_per_day: perDay }),
    onSuccess: (updated) => {
      qc.setQueryData(["dev-search", "settings"], updated);
      qc.invalidateQueries({ queryKey: ["dev-search", "searches-today"] });
      toast.success("Daily limit saved");
      onClose();
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not save"),
  });
  const label = (v: string) => (v === "off" ? "No limit" : `${v} ${v === "1" ? "search" : "searches"} per day`);
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Daily search limit</DialogTitle>
          <DialogDescription>
            How many new searches may be started per day, everyone together, so GitHub isn&apos;t searched too often.
            Resuming a stopped search doesn&apos;t count. The day starts at midnight in the company time zone. Changes are recorded with who made them.
          </DialogDescription>
        </DialogHeader>
        {q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : (
          <FormField id="searches_per_day" label="New searches per day">
            <Select id="searches_per_day" value={perDay} disabled={!q.data} onChange={(e) => setPerDay(e.target.value)}>
              {(q.data?.choices ?? []).map((v) => (
                <option key={v} value={v}>{label(v)}</option>
              ))}
            </Select>
          </FormField>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={!q.data || save.isPending || perDay === q.data.searches_per_day} onClick={() => save.mutate()}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** "This search was already run": by whom, when, how far it got; start it again only on purpose. */
function DuplicateDialog({ check, pending, onCancel, onConfirm }: { check: DevDuplicateCheck | null; pending: boolean; onCancel: () => void; onConfirm: () => void }) {
  return (
    <Dialog open={!!check} onOpenChange={(open) => !open && onCancel()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>This search was already run</DialogTitle>
          <DialogDescription>
            A search with the same locations and skills was started before. Running it again mostly finds the same
            people (those already looked up are skipped), so it is usually not needed.
          </DialogDescription>
        </DialogHeader>
        {check && (
          <div className="flex flex-col gap-3 text-sm">
            <ul className="flex max-h-56 flex-col gap-2 overflow-y-auto">
              {check.same.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-2">
                  <div className="min-w-0">
                    <p className="truncate font-medium">{r.user_name}{r.mine && <span className="font-normal text-muted-foreground"> (you)</span>}</p>
                    <p className="text-xs text-muted-foreground">
                      {formatDateTime(r.created_at)} · {r.searches_done}/{r.searches_total} searches · {r.saved.toLocaleString()} developers found
                    </p>
                  </div>
                  <StatusBadge run={r} />
                </li>
              ))}
            </ul>
            {check.total > 0 && (
              <p className="text-muted-foreground">
                {check.already_searched.toLocaleString()} of {check.total.toLocaleString()} location × skill searches have already been searched through.
              </p>
            )}
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={onCancel}>Cancel</Button>
          <Button disabled={pending} onClick={onConfirm}><Search /> Search again</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Everyone's searches (shared): who started each, its conditions and progress. Stop / Resume only where allowed. */
function AllRuns({ runs, total }: { runs: DevSearchRun[]; total: number }) {
  const act = useRunAction();
  const [activity, setActivity] = useState<DevSearchRun | null>(null);
  const table = useSort(runs, {
    by: (r) => r.user_name,
    conditions: (r) => r.locations.length * r.keywords.length,
    status: (r) => r.status,
    progress: (r) => (r.searches_total ? r.searches_done / r.searches_total : null),
    found: (r) => r.saved,
  });
  if (runs.length === 0) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Everyone&apos;s searches</CardTitle>
        <CardDescription>
          All searches by the team{total > runs.length ? ` (latest ${runs.length} of ${total})` : ""}. Only whoever started a search can stop or resume it.
        </CardDescription>
      </CardHeader>
      <CardContent className="p-0">
        <Table className="table-fixed">
          <THead>
            <TR>
              <SortTH sort={table.head("by")}>Started by</SortTH>
              <SortTH sort={table.head("conditions")}>Conditions</SortTH>
              <SortTH sort={table.head("status")} style={{ width: 120 }}>Status</SortTH>
              <SortTH sort={table.head("progress")} style={{ width: 150 }}>Progress</SortTH>
              <SortTH sort={table.head("found")} style={{ width: 80 }} className="text-right">Found</SortTH>
              <TH style={{ width: 150 }} />
            </TR>
          </THead>
          <TBody>
            {table.rows.map((r) => {
              const conditions = `${r.locations.join(", ")} × ${r.keywords.join(", ")}`;
              return (
                <TR key={r.id}>
                  <TD className="overflow-hidden">
                    <p className="truncate font-medium" title={r.user_name}>{r.user_name}{r.mine && <span className="font-normal text-muted-foreground"> (you)</span>}</p>
                    <p className="truncate text-xs text-muted-foreground">{formatDateTime(r.created_at)}</p>
                  </TD>
                  <TD className="overflow-hidden">
                    <p className="truncate" title={conditions}>{r.locations.length} locations × {r.keywords.length} skills</p>
                    <p className="truncate text-xs text-muted-foreground" title={conditions}>
                      {r.current_location ? `Now on ${r.current_location} · ${r.current_keyword}` : conditions}
                    </p>
                  </TD>
                  <TD><StatusBadge run={r} /></TD>
                  <TD className="overflow-hidden text-xs text-muted-foreground tabular">
                    <p className="truncate">{r.searches_done}/{r.searches_total} searches</p>
                    <p className="truncate">{r.checked.toLocaleString()} users checked</p>
                  </TD>
                  <TD className="text-right tabular">{r.saved.toLocaleString()}</TD>
                  <TD className="whitespace-nowrap text-right">
                    <Button size="sm" variant="ghost" title="Activity: what it did and what went wrong" aria-label="Activity" onClick={() => setActivity(r)}><History /></Button>
                    {r.can_manage && active(r) && (
                      <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate({ id: r.id, action: "stop" })}><Pause /> Stop</Button>
                    )}
                    {r.can_manage && r.status === "stopped" && (
                      <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate({ id: r.id, action: "resume" })}><Play /> Resume</Button>
                    )}
                  </TD>
                </TR>
              );
            })}
          </TBody>
        </Table>
        {activity && <RunActivity run={runs.find((r) => r.id === activity.id) ?? activity} open onOpenChange={(open) => !open && setActivity(null)} />}
      </CardContent>
    </Card>
  );
}

/** Sourcing → Developers → GitHub search: search GitHub for developers by location and skill, in the background. What they find is
 * shared on Sourcing → Developers. */
export default function SearchesPage() {
  // Yours (the current search and the form start from it) and everyone's (the shared list).
  const mine = useQuery({
    queryKey: ["dev-search", "runs", "mine"],
    queryFn: () => api.get<Page<DevSearchRun>>("/dev-search/runs", { mine: true, page_size: 10 }),
    // While a search is going, keep its progress live.
    refetchInterval: (query) => (query.state.data?.items.some(active) ? 4000 : false),
  });
  const runs = useQuery({
    queryKey: ["dev-search", "runs", "everyone"],
    queryFn: () => api.get<Page<DevSearchRun>>("/dev-search/runs", { page_size: 50 }),
    refetchInterval: (query) => (query.state.data?.items.some(active) ? 8000 : 60000),
  });
  // Every search uses the shared tokens, so the notice is about all of them.
  const tokens = useQuery({ queryKey: ["dev-search", "tokens", "everyone"], queryFn: () => api.get<SharedGithubToken[]>("/dev-search/tokens/everyone") });
  const own = mine.data?.items ?? [];
  const notice = tokensNotice(tokens.data?.filter((t) => t.owner_active));
  const current = own.find(active) ?? own[0];
  return (
    <>
      <PageHeader
        title="GitHub Searches"
        description="Finds developers on GitHub by location and skill, using the team's GitHub tokens (any working one). Searches keep going in the background until they finish; stop one, or start another with different conditions. Everyone's searches are listed below, and everyone's findings are shared on the Developers page."
        actions={
          <>
            <Button variant="outline" asChild><Link href="/github/developers"><Users /> Developers found</Link></Button>
            <Button variant="outline" asChild><Link href="/github/tokens">Keys &amp; Proxies</Link></Button>
          </>
        }
      />
      {mine.isError || runs.isError ? (
        <ErrorState error={mine.error ?? runs.error} onRetry={() => { mine.refetch(); runs.refetch(); }} />
      ) : !mine.data || !runs.data ? (
        <TableSkeleton rows={4} />
      ) : (
        <div className="flex flex-col gap-6">
          {notice && (
            <p className={`flex items-start gap-2 rounded-md border p-3 text-sm ${notice.tone === "bad" ? "border-destructive bg-destructive/10" : "border-warning bg-warning/10"}`}>
              <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
              <span>{notice.text} <Link className="underline" href="/github/tokens">See the tokens</Link></span>
            </p>
          )}
          <div className="grid items-start gap-6 xl:grid-cols-2">
            {current ? <CurrentRun run={current} /> : (
              <Card><CardContent className="py-10 text-center text-sm text-muted-foreground">You haven&apos;t searched yet. Start one with the form.</CardContent></Card>
            )}
            <NewRun latest={current} />
          </div>
          <AllRuns runs={runs.data.items} total={runs.data.total} />
        </div>
      )}
    </>
  );
}
