"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pause, Play, Search, TriangleAlert, Users } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { tokensNotice } from "@/lib/github-tokens";
import type { DevSearchRun, GithubToken, Page } from "@/lib/types";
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

/** The search being worked on (or the latest one): where it is, what it found, Stop / Resume. */
function CurrentRun({ run }: { run: DevSearchRun }) {
  const act = useRunAction();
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
        {active(run) ? (
          <Button variant="outline" disabled={act.isPending} onClick={() => act.mutate({ id: run.id, action: "stop" })}><Pause /> Stop</Button>
        ) : run.status === "stopped" ? (
          <Button disabled={act.isPending} onClick={() => act.mutate({ id: run.id, action: "resume" })}><Play /> Resume</Button>
        ) : null}
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {run.stale && (
          <p className="flex items-start gap-2 rounded-md border border-warning bg-warning/10 p-3 text-sm">
            <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
            Nothing has happened for a few minutes. Searches are run by the background worker: check that it is running.
          </p>
        )}
        {run.note && run.status !== "done" && <p className="text-sm text-muted-foreground">{run.note}{run.status === "paused" && run.resume_at && ` (${formatDateTime(run.resume_at)})`}</p>}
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
  const start = useMutation({
    mutationFn: () => api.post<DevSearchRun>("/dev-search/runs", { locations: lines(locations), keywords: lines(keywords) }),
    onSuccess: () => {
      setErrors({});
      qc.invalidateQueries({ queryKey: ["dev-search"] });
      toast.success("Search started");
    },
    onError: (err) => {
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
      </CardHeader>
      <CardContent>
        <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); start.mutate(); }}>
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField id="locations" label="Locations" error={errors.locations} hint={`${lines(locations).length} locations`}>
              <Textarea id="locations" rows={8} value={locations} onChange={(e) => setLocations(e.target.value)} />
            </FormField>
            <FormField id="keywords" label="Skills / keywords" error={errors.keywords} hint={`${lines(keywords).length} skills`}>
              <Textarea id="keywords" rows={8} value={keywords} onChange={(e) => setKeywords(e.target.value)} />
            </FormField>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={start.isPending || n === 0}><Search /> Start search</Button>
            <span className="text-sm text-muted-foreground">{n.toLocaleString()} searches</span>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function PastRuns({ runs }: { runs: DevSearchRun[] }) {
  const act = useRunAction();
  if (runs.length === 0) return null;
  return (
    <Card>
      <CardHeader><CardTitle>Earlier searches</CardTitle></CardHeader>
      <CardContent className="p-0">
        <Table>
          <THead>
            <TR><TH>Started</TH><TH>By</TH><TH>Conditions</TH><TH>Status</TH><TH className="text-right">Searches</TH><TH className="text-right">Found</TH><TH /></TR>
          </THead>
          <TBody>
            {runs.map((r) => (
              <TR key={r.id}>
                <TD className="whitespace-nowrap">{formatDateTime(r.created_at)}</TD>
                <TD>{r.user_name}</TD>
                <TD className="max-w-80 truncate text-muted-foreground" title={`${r.locations.join(", ")} × ${r.keywords.join(", ")}`}>
                  {r.locations.length} locations × {r.keywords.length} skills
                </TD>
                <TD><StatusBadge run={r} /></TD>
                <TD className="text-right tabular">{r.searches_done}/{r.searches_total}</TD>
                <TD className="text-right tabular">{r.saved}</TD>
                <TD className="text-right">
                  {r.status === "stopped" && (
                    <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate({ id: r.id, action: "resume" })}><Play /> Resume</Button>
                  )}
                </TD>
              </TR>
            ))}
          </TBody>
        </Table>
      </CardContent>
    </Card>
  );
}

/** GitHub → Searches: search GitHub for developers by location and skill, in the background. What they find is
 * shared on GitHub → Developers. */
export default function SearchesPage() {
  const runs = useQuery({
    queryKey: ["dev-search", "runs"],
    queryFn: () => api.get<Page<DevSearchRun>>("/dev-search/runs", { page_size: 20 }),
    // While a search is going, keep its progress live.
    refetchInterval: (query) => (query.state.data?.items.some(active) ? 4000 : false),
  });
  const tokens = useQuery({ queryKey: ["dev-search", "tokens"], queryFn: () => api.get<GithubToken[]>("/dev-search/tokens") });
  const items = runs.data?.items ?? [];
  const notice = tokensNotice(tokens.data);
  const current = items.find(active) ?? items[0];
  return (
    <>
      <PageHeader
        title="GitHub Searches"
        description="Finds developers on GitHub by location and skill, with your own GitHub token. Searches keep going in the background until they finish; stop one, or start another with different conditions. Everyone's findings are shared on the Developers page."
        actions={
          <>
            <Button variant="outline" asChild><Link href="/github/developers"><Users /> Developers found</Link></Button>
            <Button variant="outline" asChild><Link href="/github/tokens">Your tokens</Link></Button>
          </>
        }
      />
      {runs.isError ? (
        <ErrorState error={runs.error} onRetry={() => runs.refetch()} />
      ) : !runs.data ? (
        <TableSkeleton rows={4} />
      ) : (
        <div className="flex flex-col gap-6">
          {notice && (
            <p className={`flex items-start gap-2 rounded-md border p-3 text-sm ${notice.tone === "bad" ? "border-destructive bg-destructive/10" : "border-warning bg-warning/10"}`}>
              <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
              <span>{notice.text} <Link className="underline" href="/github/tokens">See your tokens</Link></span>
            </p>
          )}
          <div className="grid items-start gap-6 xl:grid-cols-2">
            {current ? <CurrentRun run={current} /> : (
              <Card><CardContent className="py-10 text-center text-sm text-muted-foreground">No searches yet. Start one with the form.</CardContent></Card>
            )}
            <NewRun latest={current} />
          </div>
          <PastRuns runs={items.filter((r) => r.id !== current?.id)} />
        </div>
      )}
    </>
  );
}
