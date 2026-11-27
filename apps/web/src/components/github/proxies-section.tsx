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
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import type { GithubProxies, GithubProxy } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const PAGE_SIZES = [25, 50, 100];

/** The schemes the server accepts (http, https, socks5, socks5h). */
const SCHEME = /^(https?|socks5h?):\/\//i;

/** The last check: works (and the address GitHub saw), doesn't, or not checked yet. */
function lastCheck(p: GithubProxy) {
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
  unused: { label: "Not used", variant: "muted", tip: "No GitHub requests went through it in the last 24 hours" },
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

/** Sourcing → Keys & Proxies: the proxies GitHub requests can go through. One at a time is in use (or none: direct);
 * administrators add, check and switch them. Never the password: only scheme://host:port is shown. */
/** The proxies every GitHub request can go through (Sourcing → Keys & Proxies, below the tokens). */
export function ProxiesSection() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["dev-search", "proxies"],
    queryFn: () => api.get<GithubProxies>("/dev-search/proxies"),
    refetchInterval: 30_000, // the counts and an automatic switch show without reloading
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
  const use = useMutation({
    mutationFn: (id: string | null) => api.post<GithubProxies>("/dev-search/proxies/use", { proxy_id: id }),
    onSuccess: (r, id) => {
      qc.setQueryData(["dev-search", "proxies"], r);
      const p = r.items.find((x) => x.id === id);
      toast.success(p ? `Searches now go through "${p.label}"` : "Searches now go direct (no proxy)");
    },
    onError: fail("Could not switch"),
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
  const inUse = items.find((p) => p.active);
  const manage = q.data?.can_manage ?? false;
  const noScheme = url.trim() !== "" && !SCHEME.test(url.trim());
  // A page at a time, the one in use first; searchable by name or address. All are loaded (the one in use and the
  // automatic switch need every one), so paging and searching happen here.
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(PAGE_SIZES[0]!);
  const [search, setSearch] = useState("");
  const shown = useMemo(() => {
    const words = search.toLowerCase().split(/\s+/).filter(Boolean);
    const match = (p: GithubProxy) => words.every((w) => `${p.label} ${p.address}`.toLowerCase().includes(w));
    return items.filter(match).sort((a, b) => Number(b.active) - Number(a.active));
  }, [items, search]);
  const lastPage = Math.max(1, Math.ceil(shown.length / pageSize));
  useEffect(() => setPage(1), [search, pageSize]);
  useEffect(() => {
    if (page > lastPage) setPage(lastPage); // a removed proxy can empty the last page
  }, [page, lastPage]);
  const pageItems = shown.slice((page - 1) * pageSize, page * pageSize);

  return (
    <section id="proxies" aria-label="Proxies" className="scroll-mt-20">
      <div className="flex flex-col gap-6">
        <Card>
          <CardHeader>
            <CardTitle className="flex flex-wrap items-center gap-2">
              Proxies{q.data ? ` (${items.length})` : ""}
              {q.data && (inUse ? <Badge variant="success">In use: {inUse.label}</Badge> : <Badge variant="muted">Direct: no proxy in use</Badge>)}
            </CardTitle>
            <CardDescription>
              One is in use at a time; switch whenever you need to. Only scheme, host and port are shown; the password is stored encrypted. Tokens stay private either way: the connection to GitHub is encrypted through the proxy.
              {" "}If the proxy in use stops carrying requests (unreachable, or its plan expired), the next one whose last check worked takes over. GitHub&apos;s limits and refusals are shown here but never switch it by itself: hopping addresses to get around them is what GitHub&apos;s abuse detection looks for.
              {!manage && " Anyone with GitHub access can check and switch them; only an administrator can add or remove one."}
            </CardDescription>
            {q.data && items.length > 0 && !inUse && (
              <p role="alert" className="mt-2 flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-amber-700 dark:text-amber-400">
                <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
                <span>
                  No proxy is in use: GitHub requests go direct, from the server&apos;s own address.
                  {" Choose Use this on the proxy searches should go through."}
                </span>
              </p>
            )}
            {inUse?.usage && ["often_limited", "blocked", "failing"].includes(inUse.usage.state) && (
              <p role="alert" className="mt-2 flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-amber-700 dark:text-amber-400">
                <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
                <span>
                  The proxy in use, &quot;{inUse.label}&quot;, is {HEALTH[inUse.usage.state].label.toLowerCase()}: {HEALTH[inUse.usage.state].tip}.
                </span>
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
              <EmptyState title="No proxies" description={manage ? "Add one below. Until then, GitHub requests go direct." : "GitHub requests go direct."} />
            ) : shown.length === 0 ? (
              <EmptyState title="No proxies match" description="Try another name or address." />
            ) : (
              <>
              <Table className="table-fixed">
                <THead>
                  <TR>
                    <TH style={{ width: 180 }}>Name</TH>
                    <TH>Address</TH>
                    <TH style={{ width: 250 }} title="How GitHub answered through it">Last 24 hours</TH>
                    <TH style={{ width: 230 }}>Last check</TH>
                    <TH style={{ width: 100 }}>Status</TH>
                    <TH style={{ width: manage ? 200 : 160 }} />
                  </TR>
                </THead>
                <TBody>
                  {pageItems.map((p) => (
                    <TR key={p.id}>
                      <TD className="overflow-hidden"><p className="truncate font-medium" title={p.label}>{p.label}</p></TD>
                      <TD className="overflow-hidden"><p className="truncate font-mono text-xs" title={p.address}>{p.address}</p></TD>
                      <TD className="overflow-hidden">{usageCell(p.usage)}</TD>
                      <TD className="overflow-hidden">{lastCheck(p)}</TD>
                      <TD>{p.active ? <Badge variant="success">In use</Badge> : <span className="text-muted-foreground">—</span>}</TD>
                      <TD className="whitespace-nowrap text-right">
                        {p.active ? (
                          <Button size="sm" variant="outline" disabled={use.isPending} onClick={() => use.mutate(null)} title="Go direct, without a proxy">Stop using</Button>
                        ) : (
                          <Button size="sm" variant="outline" disabled={use.isPending} onClick={() => use.mutate(p.id)} title="Every search uses this one from now on">Use this</Button>
                        )}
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
              <CardDescription>An HTTP(S) or SOCKS5 proxy with a fixed address works best. It&apos;s checked as soon as it&apos;s added; choose Use this to switch to it. Many at once? <Link className="underline" href="/settings/imports">Import them from a CSV</Link>.</CardDescription>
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
        description={removing ? `"${removing.label}" is deleted from the app.${removing.active ? " It's in use: searches go direct from now on." : ""}` : ""}
        confirmLabel="Remove"
        destructive
        onConfirm={() => (removing ? remove.mutateAsync(removing.id) : undefined)}
      />
    </section>
  );
}
