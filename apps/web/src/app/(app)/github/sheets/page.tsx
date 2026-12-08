"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Download, FileSpreadsheet, Plug, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import type { Page, SheetExport, SheetWebhook } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

/** Queued, sending (with how far), done, or failed with why. */
function exportState(e: SheetExport) {
  if (e.status === "failed") return <span className="flex min-w-0 flex-col items-start gap-1"><Badge variant="destructive">Failed</Badge><span className="line-clamp-2 text-xs text-destructive" title={e.error ?? ""}>{e.error}</span></span>;
  if (e.status === "done") return <Badge variant="success">Done</Badge>;
  const pct = e.total ? Math.round((e.sent / e.total) * 100) : 0;
  return (
    <span className="flex min-w-0 flex-col gap-1">
      <span className="text-xs">{e.status === "queued" ? "Waiting to send…" : `Sending… ${e.sent.toLocaleString()} of ${e.total.toLocaleString()}`}</span>
      <span className="h-1.5 w-full overflow-hidden rounded bg-muted"><span className="block h-full bg-primary transition-all" style={{ width: `${pct}%` }} /></span>
      {e.error && <span className="truncate text-xs text-warning" title={e.error}>Retrying: {e.error}</span>}
    </span>
  );
}

/** The Apps Script to paste into a sheet: the latest version, kept with the code. */
const SCRIPT_URL = "/api/v1/dev-search/sheet-script";

async function copyScript() {
  try {
    const res = await fetch(SCRIPT_URL, { credentials: "same-origin" });
    if (!res.ok) throw new Error(String(res.status));
    await navigator.clipboard.writeText(await res.text());
    toast.success("Script copied: paste it into Apps Script");
  } catch {
    toast.error("Couldn't copy it: use Download instead");
  }
}

/** Sourcing → My Sheets (private to each person): your Google Sheets (their Apps Script web app URL) to export developers to, and your exports. */
/** Whether the sheet answered the last time it was used or tested. */
function Connection({ hook }: { hook: SheetWebhook }) {
  if (hook.last_error) {
    return (
      <span className="flex min-w-0 flex-col items-start gap-1">
        <Badge variant="destructive" className="gap-1.5"><span className="size-1.5 rounded-full bg-current" aria-hidden />Not working</Badge>
        <span className="line-clamp-2 text-xs text-destructive" title={hook.last_error}>{hook.last_error}</span>
      </span>
    );
  }
  if (hook.last_used_at) return <Badge variant="success" className="gap-1.5"><span className="size-1.5 rounded-full bg-current" aria-hidden />Connected</Badge>;
  return <Badge variant="muted" className="gap-1.5"><span className="size-1.5 rounded-full bg-current" aria-hidden />Not checked yet</Badge>;
}

export default function SheetsPage() {
  const qc = useQueryClient();
  const hooks = useQuery({ queryKey: ["dev-search", "webhooks"], queryFn: () => api.get<SheetWebhook[]>("/dev-search/webhooks") });
  const exports = useQuery({
    queryKey: ["dev-search", "exports"],
    queryFn: () => api.get<Page<SheetExport>>("/dev-search/exports", { page_size: 20 }),
    refetchInterval: (q) => (q.state.data?.items.some((e) => e.status === "queued" || e.status === "running") ? 3000 : 30000),
  });
  const [label, setLabel] = useState("");
  const [url, setUrl] = useState("");
  const [secret, setSecret] = useState("");
  const [error, setError] = useState<string | undefined>();
  const [removing, setRemoving] = useState<SheetWebhook | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["dev-search", "webhooks"] });
  const sheets = useSort(hooks.data, {
    name: (h) => h.label,
    url: (h) => h.url,
    connection: (h) => (h.last_error ? "Not working" : h.last_used_at ? "Connected" : null),
    added: (h) => (h.exports ? h.total_added : null),
    used: (h) => h.last_used_at,
  });
  const exported = useSort(exports.data?.items, {
    when: (e) => e.created_at,
    sheet: (e) => e.webhook_label,
    developers: (e) => e.total,
    added: (e) => e.added,
    skipped: (e) => e.skipped,
    status: (e) => e.status,
  });

  const add = useMutation({
    mutationFn: () => api.post<SheetWebhook>("/dev-search/webhooks", { label, url, secret: secret || null }),
    onSuccess: async (h) => {
      setLabel("");
      setUrl("");
      setSecret("");
      setError(undefined);
      toast.success(`"${h.label}" added; checking it…`);
      test.mutate(h.id);
    },
    onError: (err) => {
      const message = err instanceof ApiError ? err.errors[0]?.message ?? err.message : "Could not add it";
      setError(message);
      toast.error(message);
    },
  });
  const test = useMutation({
    mutationFn: (id: string) => api.post<SheetWebhook>(`/dev-search/webhooks/${id}/test`),
    onSuccess: (h) => {
      refresh();
      if (h.last_error) toast.error(h.last_error);
      else toast.success(`"${h.label}" works`);
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not reach it"),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/dev-search/webhooks/${id}`),
    onSuccess: () => {
      refresh();
      toast.success("Sheet removed");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not remove it"),
  });

  return (
    <>
      <PageHeader
        title="My Sheets"
        description="Your own Google Sheets to export developers to, and your exports. Private: no one else (not even an administrator) sees or uses them. Choose developers on the Developers page, then Export to sheet."
        actions={<Button variant="outline" asChild><Link href="/github/developers">Go to Developers</Link></Button>}
      />
      <div className="flex flex-col gap-6">
        <Card>
          <CardHeader>
            <CardTitle>My sheets{hooks.data ? ` (${hooks.data.length})` : ""}</CardTitle>
            <CardDescription>Each is a sheet&apos;s Apps Script web app. Developers go to its &quot;GitHub Users&quot; tab; emails already there are skipped.</CardDescription>
          </CardHeader>
          <CardContent className="p-0">
            {hooks.isError ? (
              <ErrorState error={hooks.error} onRetry={() => hooks.refetch()} />
            ) : !hooks.data ? (
              <TableSkeleton rows={2} />
            ) : hooks.data.length === 0 ? (
              <EmptyState title="No sheets yet" description="Add one below." />
            ) : (
              <Table className="table-fixed">
                <THead>
                  <TR>
                    <SortTH sort={sheets.head("name")} style={{ width: 200 }}>Name</SortTH>
                    <SortTH sort={sheets.head("url")}>Web app URL</SortTH>
                    <SortTH sort={sheets.head("connection")} style={{ width: 200 }}>Connection</SortTH>
                    <SortTH sort={sheets.head("added")} style={{ width: 170 }} className="text-right" title="Every export to this sheet so far">Developers added</SortTH>
                    <SortTH sort={sheets.head("used")} style={{ width: 150 }}>Last used</SortTH>
                    <TH style={{ width: 96 }} />
                  </TR>
                </THead>
                <TBody>
                  {sheets.rows.map((h) => (
                    <TR key={h.id}>
                      <TD className="overflow-hidden">
                        <p className="truncate font-medium" title={h.label}>{h.label}</p>
                        {h.has_secret && <p className="text-xs text-muted-foreground">With a secret</p>}
                      </TD>
                      <TD className="overflow-hidden"><p className="truncate font-mono text-xs" title={h.url}>{h.url}</p></TD>
                      <TD className="overflow-hidden"><Connection hook={h} /></TD>
                      <TD className="text-right">
                        {h.exports === 0 ? <span className="text-muted-foreground">—</span> : (
                          <span className="flex flex-col items-end" title={h.last_result && h.last_result !== "Connected" ? `Last export: ${h.last_result}` : undefined}>
                            <span className="font-medium tabular">{h.total_added.toLocaleString()}</span>
                            <span className="text-xs text-muted-foreground tabular">
                              {h.total_skipped > 0 && `${h.total_skipped.toLocaleString()} already there · `}
                              {h.exports.toLocaleString()} {h.exports === 1 ? "export" : "exports"}
                            </span>
                          </span>
                        )}
                      </TD>
                      <TD className="text-muted-foreground">{h.last_used_at ? formatDateTime(h.last_used_at) : "—"}</TD>
                      <TD className="whitespace-nowrap text-right">
                        <Button size="sm" variant="ghost" title="Test the connection" aria-label={`Test ${h.label}`} disabled={test.isPending} onClick={() => test.mutate(h.id)}>
                          <Plug />
                        </Button>
                        <Button size="sm" variant="ghost" title="Remove" aria-label={`Remove ${h.label}`} onClick={() => setRemoving(h)}>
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

        <div className="grid gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2"><FileSpreadsheet className="size-4" aria-hidden /> Add a sheet</CardTitle>
              <CardDescription>It&apos;s tested as soon as it&apos;s added.</CardDescription>
            </CardHeader>
            <CardContent>
              <form
                className="flex flex-col gap-4"
                onSubmit={(e) => {
                  e.preventDefault();
                  add.mutate();
                }}
              >
                <FormField id="sheet_label" label="Name" hint="To tell your sheets apart, e.g. AI Collab – Texas.">
                  <Input id="sheet_label" value={label} maxLength={80} placeholder="My sheet" onChange={(e) => setLabel(e.target.value)} />
                </FormField>
                <FormField id="sheet_url" label="Web app URL" required error={error}>
                  <Input id="sheet_url" value={url} placeholder="https://script.google.com/macros/s/…/exec" onChange={(e) => setUrl(e.target.value)} />
                </FormField>
                <FormField id="sheet_secret" label="Secret" hint="Only if you set IMPORT_SECRET in the script's properties. Stored encrypted, never shown again.">
                  <Input id="sheet_secret" type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} />
                </FormField>
                <div>
                  <Button type="submit" disabled={!url.trim() || add.isPending}><Plus /> {add.isPending ? "Adding…" : "Add sheet"}</Button>
                </div>
              </form>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Setting up a sheet</CardTitle>
              <CardDescription>Once per spreadsheet.</CardDescription>
            </CardHeader>
            <CardContent>
              <div className="mb-4 flex flex-wrap gap-2">
                <Button variant="outline" size="sm" asChild>
                  <a href={SCRIPT_URL} download title="The latest version of the script"><Download /> Download the script (.gs)</a>
                </Button>
                <Button variant="outline" size="sm" onClick={copyScript} title="To paste straight into Apps Script">
                  <Copy /> Copy the script
                </Button>
              </div>
              <ol className="list-decimal space-y-2 pl-5 text-sm">
                <li>Open the spreadsheet, then <strong>Extensions → Apps Script</strong>. Replace what&apos;s in <code>Code.gs</code> with the script above (or add it as a new file).</li>
                <li>In Apps Script, <strong>Services (+) → Drive API</strong> → Add: the script shares the invitation document with it.</li>
                <li>Optional: <strong>Project Settings → Script Properties</strong>, add <code>IMPORT_SECRET</code> with a long random value, and enter the same here.</li>
                <li><strong>Deploy → New deployment → Web app</strong>: Execute as <em>Me</em>, Who has access <em>Anyone</em>. Copy the <strong>Web app URL</strong> (ends in <code>/exec</code>).</li>
                <li>After changing the script later, use <strong>Deploy → Manage deployments → Edit → New version</strong>, so the same URL runs the new code.</li>
                <li>To send the invitations every 6 hours, choose <code>createSenderTrigger</code> in the function list and click <strong>Run</strong> once (Google asks for permission the first time).</li>
              </ol>
              <p className="mt-3 text-xs text-muted-foreground">
                Developers whose email came from a commit get <code>email_source = commit</code>, so you can tell them apart in the sheet; they&apos;re emailed like the others.
              </p>
            </CardContent>
          </Card>
        </div>

        <Card>
          <CardHeader>
            <CardTitle>My exports</CardTitle>
            <CardDescription>Sent by the server in batches; you can leave this page meanwhile.</CardDescription>
          </CardHeader>
          <CardContent className="p-0">
            {exports.isError ? (
              <ErrorState error={exports.error} onRetry={() => exports.refetch()} />
            ) : !exports.data ? (
              <TableSkeleton rows={2} />
            ) : exports.data.items.length === 0 ? (
              <EmptyState title="No exports yet" description="Tick developers on the Developers page, then Export to sheet." />
            ) : (
              <Table className="table-fixed">
                <THead>
                  <TR>
                    <SortTH sort={exported.head("when")} style={{ width: 160 }}>When</SortTH>
                    <SortTH sort={exported.head("sheet")}>Sheet</SortTH>
                    <SortTH sort={exported.head("developers")} style={{ width: 110 }}>Developers</SortTH>
                    <SortTH sort={exported.head("added")} style={{ width: 110 }}>Added</SortTH>
                    <SortTH sort={exported.head("skipped")} style={{ width: 130 }}>Already there</SortTH>
                    <SortTH sort={exported.head("status")} style={{ width: 260 }}>Status</SortTH>
                  </TR>
                </THead>
                <TBody>
                  {exported.rows.map((e) => (
                    <TR key={e.id}>
                      <TD className="text-muted-foreground">{formatDateTime(e.created_at)}</TD>
                      <TD className="overflow-hidden"><p className="truncate" title={e.webhook_label}>{e.webhook_label}</p></TD>
                      <TD className="tabular">{e.total.toLocaleString()}</TD>
                      <TD className="tabular">{e.added.toLocaleString()}</TD>
                      <TD className="tabular">{e.skipped.toLocaleString()}</TD>
                      <TD className="overflow-hidden">{exportState(e)}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </div>

      <ConfirmDialog
        open={!!removing}
        onOpenChange={(open) => !open && setRemoving(null)}
        title="Remove this sheet?"
        description={removing ? `"${removing.label}" is removed from the app; the spreadsheet and its rows stay as they are. An export still sending to it stops.` : ""}
        confirmLabel="Remove"
        destructive
        onConfirm={() => (removing ? remove.mutateAsync(removing.id) : undefined)}
      />
    </>
  );
}
