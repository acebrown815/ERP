"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Plus, RefreshCw, Trash2, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { tokensNotice, tokenState } from "@/lib/github-tokens";
import type { GithubToken, SharedGithubToken } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const NEW_TOKEN_URL = "https://github.com/settings/tokens/new?description=ERP%20developer%20search";

/** Working, expiring soon, at its rate limit (used again after), or not working, with GitHub's reason. */
function status(t: GithubToken) {
  const s = tokenState(t);
  if (s.kind === "broken") {
    return (
      <div className="flex flex-col items-start gap-1">
        <Badge variant="destructive">Not working</Badge>
        <span className="max-w-72 text-xs text-destructive">{s.text}. Renew it on GitHub and check again, or add a new one.</span>
      </div>
    );
  }
  if (s.kind === "limited") {
    return (
      <div className="flex flex-col items-start gap-1">
        <Badge variant="warning">At rate limit</Badge>
        <span className="text-xs text-muted-foreground">Paused; used again after {formatDateTime(s.until)}</span>
      </div>
    );
  }
  if (s.kind === "expiring") return <Badge variant="warning">{s.text}</Badge>;
  return <Badge variant="success">Working</Badge>;
}

/** Every person's tokens, read-only: whose, label, last 4 characters, status. Never the token itself. */
function EveryonesTokens() {
  const q = useQuery({
    queryKey: ["dev-search", "tokens", "everyone"],
    queryFn: () => api.get<SharedGithubToken[]>("/dev-search/tokens/everyone"),
    refetchInterval: 60000,
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Everyone&apos;s tokens</CardTitle>
        <CardDescription>
          The tokens the team has added{q.data ? ` (${q.data.length})` : ""}. Only the last 4 characters are ever shown; each person&apos;s searches use their own tokens, and only they can check or remove them.
        </CardDescription>
      </CardHeader>
      <CardContent className="p-0">
        {q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : !q.data ? (
          <TableSkeleton rows={3} />
        ) : q.data.length === 0 ? (
          <EmptyState title="No tokens yet" description="Nobody has added a GitHub token." />
        ) : (
          <Table className="table-fixed">
            <THead>
              <TR>
                <TH>Owner</TH>
                <TH>Label</TH>
                <TH>GitHub account</TH>
                <TH style={{ width: 80 }}>Token</TH>
                <TH style={{ width: 190 }}>Status</TH>
                <TH style={{ width: 160 }}>Last used</TH>
              </TR>
            </THead>
            <TBody>
              {q.data.map((t) => (
                <TR key={t.id}>
                  <TD className="overflow-hidden">
                    <p className="truncate font-medium" title={t.owner_name}>{t.owner_name}{t.mine && <span className="font-normal text-muted-foreground"> (you)</span>}</p>
                  </TD>
                  <TD className="overflow-hidden"><p className="truncate" title={t.label}>{t.label}</p></TD>
                  <TD className="overflow-hidden"><p className="truncate" title={t.github_login ?? ""}>{t.github_login ?? "—"}</p></TD>
                  <TD className="font-mono text-xs">…{t.hint}</TD>
                  <TD className="overflow-hidden">{status(t)}</TD>
                  <TD className="text-muted-foreground">{t.last_used_at ? formatDateTime(t.last_used_at) : "Not yet"}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

/** GitHub → Tokens: your own tokens (used only by your searches), and everyone's, read-only. */
export default function GithubTokensPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["dev-search", "tokens"], queryFn: () => api.get<GithubToken[]>("/dev-search/tokens") });
  const [label, setLabel] = useState("");
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | undefined>();
  const [removing, setRemoving] = useState<GithubToken | null>(null);

  const add = useMutation({
    mutationFn: () => api.post<GithubToken>("/dev-search/tokens", { label, token }),
    onSuccess: (t) => {
      qc.invalidateQueries({ queryKey: ["dev-search", "tokens"] });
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
      qc.invalidateQueries({ queryKey: ["dev-search", "tokens"] });
      const s = tokenState(t);
      if (s.kind === "broken") toast.error(`Still not working: ${s.text}`);
      else toast.success(s.kind === "limited" ? "It works; it's at its rate limit for now" : "It works");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not check it"),
  });
  const notice = tokensNotice(q.data);
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/dev-search/tokens/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["dev-search", "tokens"] });
      toast.success("Token removed");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not remove it"),
  });

  return (
    <>
      <PageHeader
        title="GitHub Tokens"
        description="Your own GitHub tokens, used by your developer searches, and everyone else's below. A search uses one of its owner's tokens at a time and switches to the next when one stops working or reaches GitHub's rate limit; a token at its limit is used again once the limit lifts."
      />
      {notice && (
        <p className={`mb-6 flex items-start gap-2 rounded-md border p-3 text-sm ${notice.tone === "bad" ? "border-destructive bg-destructive/10" : "border-warning bg-warning/10"}`}>
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden /> {notice.text}
        </p>
      )}
      <div className="flex flex-col gap-6">
        <Card>
          <CardHeader>
            <CardTitle>Your tokens</CardTitle>
            <CardDescription>Stored encrypted. Only the last 4 characters are shown.</CardDescription>
          </CardHeader>
          <CardContent className="p-0">
            {q.isError ? (
              <ErrorState error={q.error} onRetry={() => q.refetch()} />
            ) : !q.data ? (
              <TableSkeleton rows={3} />
            ) : q.data.length === 0 ? (
              <EmptyState title="No tokens yet" description="Add one to start searching for developers." />
            ) : (
              <Table>
                <THead>
                  <TR><TH>Label</TH><TH>GitHub account</TH><TH>Token</TH><TH>Status</TH><TH>Expires</TH><TH>Last used</TH><TH /></TR>
                </THead>
                <TBody>
                  {q.data.map((t) => (
                    <TR key={t.id}>
                      <TD className="font-medium">{t.label}</TD>
                      <TD>{t.github_login ?? "—"}</TD>
                      <TD className="font-mono text-xs">…{t.hint}</TD>
                      <TD>{status(t)}</TD>
                      <TD className="whitespace-nowrap text-muted-foreground">{t.expires_at ? formatDateTime(t.expires_at) : "No expiry date"}</TD>
                      <TD className="whitespace-nowrap text-muted-foreground">{t.last_used_at ? formatDateTime(t.last_used_at) : "Not yet"}</TD>
                      <TD className="whitespace-nowrap text-right">
                        <Button size="sm" variant="ghost" title="Ask GitHub about it again" aria-label={`Check ${t.label} again`} disabled={check.isPending} onClick={() => check.mutate(t.id)}>
                          <RefreshCw />
                        </Button>
                        <Button size="sm" variant="ghost" aria-label={`Remove ${t.label}`} onClick={() => setRemoving(t)}>
                          <Trash2 />
                        </Button>
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            )}
          </CardContent>
        </Card>

        <EveryonesTokens />

        <Card className="max-w-2xl">
          <CardHeader>
            <CardTitle className="flex items-center gap-2"><KeyRound className="size-4" aria-hidden /> Add a token</CardTitle>
            <CardDescription>
              Create one on GitHub (
              <a className="underline" href={NEW_TOKEN_URL} target="_blank" rel="noreferrer">Settings → Developer settings → Tokens</a>
              ). No scopes are needed: it only reads public profiles. It&apos;s checked with GitHub before it&apos;s saved.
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
