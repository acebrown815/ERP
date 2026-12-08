"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Network, Plus, RefreshCw, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { PageControls } from "@/components/erp/data-table";
import { FormField } from "@/components/erp/form-field";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import type { GithubProxies, GithubProxy } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const PAGE_SIZES = [25, 50, 100];

/** The schemes the server accepts (http, https, socks5, socks5h). */
const SCHEME = /^(https?|socks5h?):\/\//i;

/** Resting after problems (given to no token until then), or the last check: works (and the address GitHub saw),
 * doesn't, or not checked yet. */
function lastCheck(p: GithubProxy) {
  if (p.resting_until && new Date(p.resting_until) > new Date()) {
    return (
      <span className="flex min-w-0 flex-col items-start gap-1">
        <Badge variant="warning">Resting until {formatDateTime(p.resting_until)}</Badge>
        <span className="line-clamp-2 text-xs text-muted-foreground" title={p.last_error ?? ""}>{p.last_error}</span>
      </span>
    );
  }
  if (p.last_ok === null || p.last_ok === undefined) return <span className="text-muted-foreground">Not checked yet</span>;
  if (!p.last_ok) {
    return (
      <span className="flex min-w-0 flex-col items-start gap-1">
        <Badge variant="destructive">Not working</Badge>
        <span className="line-clamp-2 text-xs text-destructive" title={p.last_error ?? ""}>{p.last_error}</span>
      </span>
    );
  }
  return (
    <span className="flex min-w-0 flex-col items-start gap-1">
      <Badge variant="success">Working</Badge>
      <span className="truncate text-xs text-muted-foreground" title="The address GitHub sees">{p.last_ip ? `GitHub sees ${p.last_ip}` : ""}{p.last_checked_at ? ` · ${formatDateTime(p.last_checked_at)}` : ""}</span>
    </span>
  );
}

type Usage = NonNullable<GithubProxy["usage"]>;

const HEALTH: Record<Usage["state"], { label: string; variant: "success" | "warning" | "destructive" | "muted"; tip: string }> = {
  unused: { label: "No GitHub use", variant: "muted", tip: "No GitHub requests went through it in the last 24 hours (the job scraper may still use it: see the next column)" },
  healthy: { label: "Healthy", variant: "success", tip: "GitHub answered normally" },
  often_limited: { label: "Often limited", variant: "warning", tip: "GitHub's rate limits hit often: searches slow down by themselves; consider fewer searches at once" },
  blocked: { label: "Blocked", variant: "destructive", tip: "GitHub refused this address (HTTP 451, or 403 without a limit): consider another proxy" },
  failing: { label: "Failing", variant: "destructive", tip: "The proxy itself couldn't carry many requests (unreachable, or its plan expired)" },
};

/** The last 24 hours: requests through it and how GitHub answered. */
function usageCell(u: GithubProxy["usage"]) {
  if (!u) return <span className="text-muted-foreground">—</span>;
  const h = HEALTH[u.state];
  const n = (x: number) => x.toLocaleString();
  const share = (x: number) => (u.requests ? ` (${Math.round((x / u.requests) * 100)}%)` : "");
  return (
    <span className="flex min-w-0 flex-col items-start gap-1" title={h.tip}>
      <Badge variant={h.variant}>{h.label}</Badge>
      {u.requests > 0 && (
        <span className="text-xs text-muted-foreground">
          {n(u.requests)} requests
          {u.limited > 0 && <> · <span className="text-amber-600 dark:text-amber-500">{n(u.limited)} limited{share(u.limited)}</span></>}
          {u.blocked > 0 && <> · <span className="text-destructive">{n(u.blocked)} blocked</span></>}
          {u.failed > 0 && <> · <span className="text-destructive">{n(u.failed)} failed</span></>}
        </span>
      )}
    </span>
  );
}

/** What the job scraper sent through it, in the scrapes of the last 24 hours. */
function scraperCell(s: GithubProxy["scraper"]) {
  if (!s || !s.requests) return <span className="text-muted-foreground">—</span>;
  return (
    <span className="text-xs text-muted-foreground">
      <span className="tabular-nums text-sm text-foreground">{s.requests.toLocaleString()}</span> requests
      {s.blocked > 0 && <> · <span className="text-amber-600 dark:text-amber-500" title="A job site refused it (403 / 429); it rested for that site">{s.blocked.toLocaleString()} refused</span></>}
      {s.failed > 0 && <> · <span className="text-destructive" title="The proxy itself couldn't carry the request">{s.failed.toLocaleString()} failed</span></>}
    </span>
  );
}

/** Sourcing → Keys & Proxies: the proxies GitHub requests go through. Each token is given one and keeps it; one with
 * problems rests and its tokens move. Administrators add and remove them; anyone checks them. Never the password:
 * only scheme://host:port is shown. */
export function ProxiesSection() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["dev-search", "proxies"],
    queryFn: () => api.get<GithubProxies>("/dev-search/proxies"),
    refetchInterval: 30_000, // the counts and a proxy resting show without reloading
  });
  const [label, setLabel] = useState("");
  const [url, setUrl] = useState("");
  const [error, setError] = useState<string | undefined>();
  const [removing, setRemoving] = useState<GithubProxy | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["dev-search", "proxies"] });
  const fail = (fallback: string) => (err: unknown) => toast.error(err instanceof ApiError ? err.message : fallback);

  const check = useMutation({
    mutationFn: (id: string) => api.post<GithubProxy>(`/dev-search/proxies/${id}/check`),
    onSuccess: (p) => {
      const before = q.data?.items.find((x) => x.id === p.id)?.last_ip;
      refresh();
      if (p.last_ok && before && p.last_ip && before !== p.last_ip) {
        toast.warning(`"${p.label}" changed address: GitHub saw ${before} last time, ${p.last_ip} now. A proxy that rotates its address can look like abuse to GitHub; prefer a fixed (sticky) one.`, { duration: 10000 });
      } else if (p.last_ok) toast.success(p.last_ip ? `"${p.label}" works: GitHub sees ${p.last_ip}` : `"${p.label}" works`);
      else toast.error(p.last_error ?? "It doesn't work");
    },
    onError: fail("Could not check it"),
  });
  const add = useMutation({
    mutationFn: () => api.post<GithubProxy>("/dev-search/proxies", { label, url }),
    onSuccess: (p) => {
      setLabel("");
      setUrl("");
      setError(undefined);
      toast.success(`"${p.label}" added; checking it…`);
      refresh();
      check.mutate(p.id);
    },
    onError: (err) => {
      const message = err instanceof ApiError ? err.errors[0]?.message ?? err.message : "Could not add it";
      setError(message);
      toast.error(message);
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/dev-search/proxies/${id}`),
    onSuccess: () => {
      refresh();
      toast.success("Proxy removed");
    },
    onError: fail("Could not remove it"),
  });

  const items = useMemo(() => q.data?.items ?? [], [q.data]);
  const now = new Date();
  const resting = items.filter((p) => p.resting_until && new Date(p.resting_until) > now);
  const usable = items.filter((p) => !resting.includes(p) && p.last_ok !== false);
  const manage = q.data?.can_manage ?? false;
  const noScheme = url.trim() !== "" && !SCHEME.test(url.trim());
  // A page at a time, those carrying the most tokens first; searchable by name or address. All are loaded (for the
  // counts above), so paging and searching happen here.
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(PAGE_SIZES[0]!);
  const [search, setSearch] = useState("");
  const shown = useMemo(() => {
    const words = search.toLowerCase().split(/\s+/).filter(Boolean);
    const match = (p: GithubProxy) => words.every((w) => `${p.label} ${p.address}`.toLowerCase().includes(w));
    return items.filter(match).sort((a, b) => b.tokens - a.tokens);
  }, [items, search]);
  // Sorting orders all of them, then pages.
  const table = useSort(shown, {
    name: (p) => p.label,
    address: (p) => p.address,
    github: (p) => p.usage?.requests,
    scraper: (p) => p.scraper?.requests || null,
    status: (p) => (p.resting_until && new Date(p.resting_until) > now ? "Resting" : p.last_ok === null || p.last_ok === undefined ? null : p.last_ok ? "Working" : "Not working"),
    tokens: (p) => p.tokens,
  });
  const lastPage = Math.max(1, Math.ceil(shown.length / pageSize));
  useEffect(() => setPage(1), [search, pageSize, table.sort]);
  useEffect(() => {
    if (page > lastPage) setPage(lastPage); // a removed proxy can empty the last page
  }, [page, lastPage]);
  const pageItems = table.rows.slice((page - 1) * pageSize, page * pageSize);

  return (
    <section id="proxies" aria-label="Proxies" className="scroll-mt-20">
      <div className="flex flex-col gap-6">
        <Card>
          <CardHeader>
            <CardTitle className="flex flex-wrap items-center gap-2">
              Proxies{q.data ? ` (${items.length})` : ""}
              {q.data && items.length > 0 && <Badge variant={usable.length ? "success" : "destructive"}>{usable.length} usable</Badge>}
              {resting.length > 0 && <Badge variant="warning">{resting.length} resting</Badge>}
            </CardTitle>
            <CardDescription>
              Each GitHub token is given its own proxy (the one carrying the fewest tokens) and keeps it, so GitHub always sees an account at the same address. A token moves to another proxy by itself when its proxy can&apos;t carry requests, GitHub refuses its address, its last check failed, or it carried too much in the last 10 minutes. A proxy with problems rests for a while (longer each time); a check that works ends its rest.
              {" "}A token at GitHub&apos;s rate limit keeps its proxy and waits: the limits are per account, so another address can&apos;t help, and an account hopping addresses is what GitHub&apos;s abuse detection looks for.
              {" "}The job scraper (Bidding → Job scraper) uses all of them in turn, whatever tokens they carry.
              {" "}Only scheme, host and port are shown; the password is stored encrypted.
              {!manage && " Anyone with GitHub access can check them; only an administrator can add or remove one."}
            </CardDescription>
            {q.data && items.length > 0 && usable.length === 0 && (
              <p role="alert" className="mt-2 flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
                <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
                <span>No proxy can be used right now (all resting or failing their check): searches wait rather than go direct. Check them, or add another.</span>
              </p>
            )}
            {(items.length > PAGE_SIZES[0]! || search) && (
              <div className="relative mt-2 max-w-sm">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
                <Input className="pl-8" type="search" value={search} placeholder="Search name or address" aria-label="Search proxies" onChange={(e) => setSearch(e.target.value)} />
              </div>
            )}
          </CardHeader>
          <CardContent className="p-0">
            {q.isError ? (
              <ErrorState error={q.error} onRetry={() => q.refetch()} />
            ) : !q.data ? (
              <TableSkeleton rows={2} />
            ) : items.length === 0 ? (
              <EmptyState title="No proxies" description={manage ? "Add one below. Until then, GitHub requests go direct, from the server's own address." : "GitHub requests go direct."} />
            ) : shown.length === 0 ? (
              <EmptyState title="No proxies match" description="Try another name or address." />
            ) : (
              <>
              <Table className="table-fixed">
                <THead>
                  <TR>
                    <SortTH sort={table.head("name")} style={{ width: 180 }}>Name</SortTH>
                    <SortTH sort={table.head("address")}>Address</SortTH>
                    <SortTH sort={table.head("github")} style={{ width: 250 }} title="How GitHub answered through it">GitHub, last 24 hours</SortTH>
                    <SortTH sort={table.head("scraper")} style={{ width: 190 }} title="Requests the job scraper sent through it, in the scrapes of the last 24 hours">Job scraper, 24 hours</SortTH>
                    <SortTH sort={table.head("status")} style={{ width: 230 }}>Status</SortTH>
                    <SortTH sort={table.head("tokens")} style={{ width: 90 }} title="GitHub tokens whose requests go through it">Tokens</SortTH>
                    <TH style={{ width: manage ? 96 : 56 }} />
                  </TR>
                </THead>
                <TBody>
                  {pageItems.map((p) => (
                    <TR key={p.id}>
                      <TD className="overflow-hidden"><p className="truncate font-medium" title={p.label}>{p.label}</p></TD>
                      <TD className="overflow-hidden"><p className="truncate font-mono text-xs" title={p.address}>{p.address}</p></TD>
                      <TD className="overflow-hidden">{usageCell(p.usage)}</TD>
                      <TD className="overflow-hidden">{scraperCell(p.scraper)}</TD>
                      <TD className="overflow-hidden">{lastCheck(p)}</TD>
                      <TD className="tabular-nums">{p.tokens ? p.tokens.toLocaleString() : <span className="text-muted-foreground">—</span>}</TD>
                      <TD className="whitespace-nowrap text-right">
                        <Button size="sm" variant="ghost" title="Check it reaches GitHub" aria-label={`Check ${p.label}`} disabled={check.isPending} onClick={() => check.mutate(p.id)}>
                          <RefreshCw />
                        </Button>
                        {manage && (
                          <Button size="sm" variant="ghost" title="Remove" aria-label={`Remove ${p.label}`} onClick={() => setRemoving(p)}>
                            <Trash2 />
                          </Button>
                        )}
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
              <PageControls
                lastPage={lastPage}
                pagination={{
                  page,
                  pageSize,
                  total: shown.length,
                  noun: search ? (shown.length === 1 ? "proxy matches" : "proxies match") : shown.length === 1 ? "proxy" : "proxies",
                  onPageChange: setPage,
                  pageSizes: PAGE_SIZES,
                  onPageSizeChange: setPageSize,
                }}
              />
              </>
            )}
          </CardContent>
        </Card>

        {manage && (
          <Card className="max-w-2xl">
            <CardHeader>
              <CardTitle className="flex items-center gap-2"><Network className="size-4" aria-hidden /> Add a proxy</CardTitle>
              <CardDescription>An HTTP(S) or SOCKS5 proxy with a fixed address works best. It&apos;s checked as soon as it&apos;s added, and tokens are given it from then on (the new ones first, then those moving off a proxy with problems or carrying too much). Many at once? <Link className="underline" href="/settings/imports">Import them from a CSV</Link>.</CardDescription>
            </CardHeader>
            <CardContent>
              <form
                className="flex flex-col gap-4"
                onSubmit={(e) => {
                  e.preventDefault();
                  add.mutate();
                }}
              >
                <FormField id="proxy_label" label="Name" hint="To tell them apart, e.g. Office VPS.">
                  <Input id="proxy_label" value={label} maxLength={80} placeholder="Office VPS" onChange={(e) => setLabel(e.target.value)} />
                </FormField>
                <FormField
                  id="proxy_url"
                  label="Address"
                  required
                  error={error}
                  hint={
                    noScheme ? (
                      <span role="alert" className="flex flex-wrap items-center gap-x-2 text-amber-600 dark:text-amber-500">
                        <AlertTriangle className="size-3.5 shrink-0" aria-hidden />
                        It must start with http://, https:// or socks5://.
                        <button type="button" className="font-medium underline underline-offset-2" onClick={() => setUrl(`http://${url.trim()}`)}>
                          Add http://
                        </button>
                      </span>
                    ) : (
                      "http://user:password@host:port, https://… or socks5://…"
                    )
                  }
                >
                  <Input
                    id="proxy_url"
                    type="password"
                    autoComplete="off"
                    value={url}
                    placeholder="http://user:password@host:port"
                    aria-invalid={noScheme || undefined}
                    onChange={(e) => {
                      setUrl(e.target.value);
                      setError(undefined);
                    }}
                  />
                </FormField>
                <div>
                  <Button type="submit" disabled={!url.trim() || noScheme || add.isPending}><Plus /> {add.isPending ? "Adding…" : "Add proxy"}</Button>
                </div>
              </form>
            </CardContent>
          </Card>
        )}
      </div>

      <ConfirmDialog
        open={!!removing}
        onOpenChange={(open) => !open && setRemoving(null)}
        title="Remove this proxy?"
        description={removing ? `"${removing.label}" is deleted from the app.${removing.tokens ? ` Its ${removing.tokens === 1 ? "token moves" : `${removing.tokens} tokens move`} to the other proxies (direct if it's the last one).` : ""}` : ""}
        confirmLabel="Remove"
        destructive
        onConfirm={() => (removing ? remove.mutateAsync(removing.id) : undefined)}
      />
    </section>
  );
}
