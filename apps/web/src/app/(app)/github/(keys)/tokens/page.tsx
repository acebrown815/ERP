"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Plus, RefreshCw, Search, Trash2, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { PageControls } from "@/components/erp/data-table";
import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH } from "@/components/ui/sort";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { useServerSortHead } from "@/lib/server-sort";
import { tokensNotice, tokenState } from "@/lib/github-tokens";
import type { GithubToken, Page, SharedGithubToken } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const PAGE_SIZES = [25, 50, 100];
const NEW_TOKEN_URL = "https://github.com/settings/tokens/new?description=ERP%20developer%20search";

/** Working, expiring soon, at its rate limit (used again after), or not working, with GitHub's reason. */
function status(t: GithubToken, mine: boolean) {
  const s = tokenState(t);
  if (s.kind === "broken") {
    return (
      <div className="flex min-w-0 flex-col items-start gap-1">
        <Badge variant="destructive">Not working</Badge>
        <span className="line-clamp-2 text-xs text-destructive" title={s.text}>
          {s.text}{mine && ". Renew it on GitHub and check again, or add a new one."}
        </span>
      </div>
    );
  }
  if (s.kind === "limited") {
    return (
      <div className="flex min-w-0 flex-col items-start gap-1">
        <Badge variant="warning">At rate limit</Badge>
        <span className="truncate text-xs text-muted-foreground">Used again after {formatDateTime(s.until)}</span>
      </div>
    );
  }
  if (s.kind === "expiring") return <Badge variant="warning">{s.text}</Badge>;
  return <Badge variant="success">Working</Badge>;
}

/** The proxy the token's requests go through, and why it last moved (to another proxy, by itself). */
function proxyCell(t: SharedGithubToken) {
  if (!t.proxy_label) {
    return <span className="text-xs text-muted-foreground" title="Given a proxy at its next request; direct only while no proxy is saved">{t.proxy_since ? "Moves at its next request" : "Not given one yet"}</span>;
  }
  const since = t.proxy_since ? `On it since ${formatDateTime(t.proxy_since)}` : "";
  return (
    <div className="flex min-w-0 flex-col items-start gap-0.5" title={[since, t.proxy_note ? `Last move: ${t.proxy_note}` : ""].filter(Boolean).join("\n")}>
      <span className="max-w-full truncate">{t.proxy_label}</span>
      {t.proxy_note && <span className="line-clamp-2 text-xs text-muted-foreground">{t.proxy_note}</span>}
    </div>
  );
}

/** Sourcing → Keys & Proxies: everyone's tokens in one list (never the token itself). Every search uses any working one;
 * anyone can check one, only the owner can remove theirs. */
export default function GithubTokensPage() {
  const qc = useQueryClient();
  // All of them for the count and the notice; the table shows a page at a time (yours first), searchable.
  const all = useQuery({
    queryKey: ["dev-search", "tokens", "everyone"],
    queryFn: () => api.get<SharedGithubToken[]>("/dev-search/tokens/everyone"),
    refetchInterval: 60000,
  });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(PAGE_SIZES[0]!);
  const [search, setSearch] = useState("");
  const [term, setTerm] = useState("");
  useEffect(() => {
    const t = setTimeout(() => {
      setTerm(search.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(t);
  }, [search]);
  const sort = useServerSortHead<"owner" | "label" | "github_login" | "status" | "proxy" | "expires_at" | "last_used_at">(() => setPage(1));
  const q = useQuery({
    queryKey: ["dev-search", "tokens", "everyone", "page", { page, pageSize, term, ...sort.params }],
    queryFn: () =>
      api.get<Page<SharedGithubToken>>("/dev-search/tokens/everyone/page", { page, page_size: pageSize, ...(term ? { q: term } : {}), ...sort.params }),
    placeholderData: keepPreviousData,
    refetchInterval: 60000,
  });
  // A removed token can leave the last page empty: step back to the one before.
  useEffect(() => {
    if (q.data && q.data.items.length === 0 && q.data.total > 0 && page > 1) setPage(Math.max(1, Math.ceil(q.data.total / pageSize)));
  }, [q.data, page, pageSize]);
  const [label, setLabel] = useState("");
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | undefined>();
  const [removing, setRemoving] = useState<SharedGithubToken | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["dev-search", "tokens"] });

  const add = useMutation({
    mutationFn: () => api.post<GithubToken>("/dev-search/tokens", { label, token }),
    onSuccess: (t) => {
      refresh();
      setLabel("");
      setToken("");
      setError(undefined);
      toast.success(t.github_login ? `Token added for ${t.github_login}` : "Token added");
    },
    onError: (err) => {
      const message = err instanceof ApiError ? err.errors[0]?.message ?? err.message : "Could not add the token";
      setError(message);
      toast.error(message);
    },
  });
  const check = useMutation({
    mutationFn: (id: string) => api.post<GithubToken>(`/dev-search/tokens/${id}/check`),
    onSuccess: (t) => {
      refresh();
      const s = tokenState(t);
      if (s.kind === "broken") toast.error(`Still not working: ${s.text}`);
      else toast.success(s.kind === "limited" ? "It works; it's at its rate limit for now" : "It works");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not check it"),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/dev-search/tokens/${id}`),
    onSuccess: () => {
      refresh();
      toast.success("Token removed");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not remove it"),
  });
  const notice = tokensNotice(all.data?.filter((t) => t.owner_active));

  return (
    <>
      <PageHeader
        title="GitHub Tokens"
        description="The team's GitHub tokens, shared: every search uses a random working one for each request, skipping any that stopped working or reached GitHub's rate limit (used again once the limit lifts). Each token's requests go through its own proxy."
      />
      {notice && (
        <p className={`mb-6 flex items-start gap-2 rounded-md border p-3 text-sm ${notice.tone === "bad" ? "border-destructive bg-destructive/10" : "border-warning bg-warning/10"}`}>
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden /> {notice.text}
        </p>
      )}
      <div className="flex flex-col gap-6">
        <Card>
          <CardHeader>
            <CardTitle>Tokens{all.data ? ` (${all.data.length.toLocaleString()})` : ""}</CardTitle>
            <CardDescription>Stored encrypted; only the last 4 characters are ever shown. You can check any of them, and remove your own.</CardDescription>
            {(all.data?.length ?? 0) > PAGE_SIZES[0]! || term ? (
              <div className="relative mt-2 max-w-sm">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
                <Input className="pl-8" type="search" value={search} placeholder="Search owner, label or GitHub account" aria-label="Search tokens" onChange={(e) => setSearch(e.target.value)} />
              </div>
            ) : null}
          </CardHeader>
          <CardContent className="p-0">
            {q.isError ? (
              <ErrorState error={q.error} onRetry={() => q.refetch()} />
            ) : !q.data ? (
              <TableSkeleton rows={3} />
            ) : q.data.total === 0 ? (
              term ? (
                <EmptyState title="No tokens match" description="Try another name, label or GitHub account." />
              ) : (
                <EmptyState title="No tokens yet" description="Add one below to start searching for developers." />
              )
            ) : (
              <>
              <Table className="table-fixed">
                <THead>
                  <TR>
                    <SortTH sort={sort.head("owner")}>Owner</SortTH>
                    <SortTH sort={sort.head("label")}>Label</SortTH>
                    <SortTH sort={sort.head("github_login")}>GitHub account</SortTH>
                    <TH style={{ width: 80 }}>Token</TH>
                    <SortTH sort={sort.head("status")} style={{ width: 200 }}>Status</SortTH>
                    <SortTH sort={sort.head("proxy")} style={{ width: 190 }} title="The proxy its requests go through; it moves by itself when that proxy has problems">Proxy</SortTH>
                    <SortTH sort={sort.head("expires_at", true)} style={{ width: 150 }}>Expires</SortTH>
                    <SortTH sort={sort.head("last_used_at", true)} style={{ width: 150 }}>Last used</SortTH>
                    <TH style={{ width: 96 }} />
                  </TR>
                </THead>
                <TBody>
                  {q.data.items.map((t) => (
                    <TR key={t.id}>
                      <TD className="overflow-hidden">
                        <p className="truncate font-medium" title={t.owner_name}>{t.owner_name}{t.mine && <span className="font-normal text-muted-foreground"> (you)</span>}</p>
                      </TD>
                      <TD className="overflow-hidden"><p className="truncate" title={t.label}>{t.label}</p></TD>
                      <TD className="overflow-hidden"><p className="truncate" title={t.github_login ?? ""}>{t.github_login ?? "—"}</p></TD>
                      <TD className="font-mono text-xs">…{t.hint}</TD>
                      <TD className="overflow-hidden">
                        {t.owner_active ? status(t, t.mine) : <Badge variant="muted" title="Its owner was deactivated, so searches no longer use it">Not used (owner deactivated)</Badge>}
                      </TD>
                      <TD className="overflow-hidden">{proxyCell(t)}</TD>
                      <TD className="text-muted-foreground">{t.expires_at ? formatDateTime(t.expires_at) : "No expiry date"}</TD>
                      <TD className="text-muted-foreground">{t.last_used_at ? formatDateTime(t.last_used_at) : "Not yet"}</TD>
                      <TD className="whitespace-nowrap text-right">
                        <Button size="sm" variant="ghost" title="Ask GitHub about it again" aria-label={`Check ${t.label} again`} disabled={check.isPending} onClick={() => check.mutate(t.id)}>
                          <RefreshCw />
                        </Button>
                        {t.mine && (
                          <Button size="sm" variant="ghost" title="Remove" aria-label={`Remove ${t.label}`} onClick={() => setRemoving(t)}>
                            <Trash2 />
                          </Button>
                        )}
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
              <PageControls
                lastPage={Math.max(1, Math.ceil(q.data.total / pageSize))}
                pagination={{
                  page,
                  pageSize,
                  total: q.data.total,
                  noun: term ? (q.data.total === 1 ? "token matches" : "tokens match") : q.data.total === 1 ? "token" : "tokens",
                  onPageChange: setPage,
                  pageSizes: PAGE_SIZES,
                  onPageSizeChange: (size) => {
                    setPageSize(size);
                    setPage(1);
                  },
                }}
              />
              </>
            )}
          </CardContent>
        </Card>

        <Card className="max-w-2xl">
          <CardHeader>
            <CardTitle className="flex items-center gap-2"><KeyRound className="size-4" aria-hidden /> Add a token</CardTitle>
            <CardDescription>
              Create one on GitHub (
              <a className="underline" href={NEW_TOKEN_URL} target="_blank" rel="noreferrer">Settings → Developer settings → Tokens</a>
              ). No scopes are needed: it only reads public profiles. It&apos;s checked with GitHub before it&apos;s saved, and then shared: everyone&apos;s searches can use it.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form
              className="flex flex-col gap-4"
              onSubmit={(e) => {
                e.preventDefault();
                add.mutate();
              }}
            >
              <FormField id="token_label" label="Label" hint="To tell your tokens apart, e.g. personal or work account.">
                <Input id="token_label" value={label} maxLength={80} placeholder="personal" onChange={(e) => setLabel(e.target.value)} />
              </FormField>
              <FormField id="token_value" label="Token" required error={error}>
                <Input
                  id="token_value"
                  type="password"
                  autoComplete="off"
                  value={token}
                  placeholder="ghp_… or github_pat_…"
                  onChange={(e) => setToken(e.target.value)}
                />
              </FormField>
              <div>
                <Button type="submit" disabled={!token.trim() || add.isPending}><Plus /> {add.isPending ? "Checking…" : "Add token"}</Button>
              </div>
            </form>
          </CardContent>
        </Card>
      </div>

      <ConfirmDialog
        open={!!removing}
        onOpenChange={(open) => !open && setRemoving(null)}
        title="Remove this token?"
        description={removing ? `"${removing.label}" (…${removing.hint}) is deleted from the app. It still works on GitHub until you revoke it there.` : ""}
        confirmLabel="Remove"
        destructive
        onConfirm={() => (removing ? remove.mutateAsync(removing.id) : undefined)}
      />
    </>
  );
}
