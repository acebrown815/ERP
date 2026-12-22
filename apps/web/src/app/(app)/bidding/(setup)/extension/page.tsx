"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import type { ExtensionRelease, ExtensionReleases } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const KEY = ["extension-releases"];

function formatSize(bytes: number): string {
  return bytes < 1024 ** 2 ? `${(bytes / 1024).toFixed(0)} KB` : `${(bytes / 1024 ** 2).toFixed(1)} MB`;
}

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? [err.message, ...err.errors.map((e) => e.message)].filter((m, i, a) => a.indexOf(m) === i).join(" · ") : fallback;
}

function href(r: ExtensionRelease): string {
  return `/api/v1/extension/releases/${r.id}/download`;
}

/** Bidding → BidBot & Settings → BidBot Extension: download the packed extension and load it in Chrome. */
export default function ExtensionPage() {
  const qc = useQueryClient();
  const [uploading, setUploading] = useState(false);
  const [deleting, setDeleting] = useState<ExtensionRelease | null>(null);
  const q = useQuery({ queryKey: KEY, queryFn: () => api.get<ExtensionReleases>("/extension/releases") });
  const [latest, ...older] = q.data?.items ?? [];
  const canManage = !!q.data?.can_manage;

  return (
    <>
      <PageHeader
        title="BidBot Extension"
        description="The Chrome extension for job matching and application autofill. Download it, then load it in Chrome as shown below."
        actions={canManage && <Button variant="outline" onClick={() => setUploading(true)}><Upload /> Upload new version</Button>}
      />
      {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !q.data ? <TableSkeleton rows={3} /> : !latest ? (
        <EmptyState
          title="No version uploaded yet"
          description={canManage ? "Pack the extension (npm run pack in the BidExtension folder) and upload the zip it makes." : "Ask your manager to upload the extension."}
        />
      ) : (
        <div className="flex flex-col gap-4">
          <Card>
            <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
              <div className="flex flex-col gap-1">
                <CardTitle className="flex items-center gap-2">{latest.name} {latest.version} <Badge>Latest</Badge></CardTitle>
                <CardDescription>Uploaded {formatDateTime(latest.created_at)} · {formatSize(latest.size)}</CardDescription>
              </div>
              <Button asChild>
                <a href={href(latest)} download><Download /> Download {latest.filename}</a>
              </Button>
            </CardHeader>
            {latest.notes && (
              <CardContent>
                <p className="whitespace-pre-line text-sm">{latest.notes}</p>
              </CardContent>
            )}
          </Card>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader><CardTitle>Install</CardTitle></CardHeader>
              <CardContent>
                <ol className="flex list-decimal flex-col gap-2 pl-5 text-sm">
                  <li>Download the zip, right-click it and choose <strong>Extract All</strong>. Extract it somewhere it can stay, such as your Documents folder: you get a <strong>BidBot</strong> folder. Chrome runs the extension from that folder, so don&rsquo;t delete or move it.</li>
                  <li>In Chrome, open <code className="rounded bg-muted px-1">chrome://extensions</code> (type it in the address bar).</li>
                  <li>Turn on <strong>Developer mode</strong>, top right.</li>
                  <li>Click <strong>Load unpacked</strong> and choose the <strong>BidBot</strong> folder (the one with manifest.json in it).</li>
                  <li>Click the puzzle icon next to the address bar and pin <strong>BidBot</strong>. On a job page, click it to open the BidBot panel, then set up your profile, resume and AI key.</li>
                </ol>
              </CardContent>
            </Card>
            <Card>
              <CardHeader><CardTitle>Update to a new version</CardTitle></CardHeader>
              <CardContent>
                <ol className="flex list-decimal flex-col gap-2 pl-5 text-sm">
                  <li>Download the new zip and extract it to the <strong>same place</strong> as before, replacing the files in the BidBot folder.</li>
                  <li>Open <code className="rounded bg-muted px-1">chrome://extensions</code> and click the reload arrow on the BidBot card.</li>
                  <li>Reload any job page you have open.</li>
                </ol>
                <p className="mt-3 text-sm text-muted-foreground">Your profile and settings stay as long as the folder stays in the same place. If you load it from a new folder instead, Chrome treats it as a new extension and starts empty: before moving it, use <strong>Export All Data</strong> on the BidBot profile page, and <strong>Import All Data</strong> afterwards.</p>
              </CardContent>
            </Card>
          </div>

          {older.length > 0 && (
            <Card>
              <CardHeader><CardTitle>Earlier versions</CardTitle></CardHeader>
              <CardContent className="p-0">
                <Releases rows={older} canManage={canManage} onDelete={setDeleting} />
              </CardContent>
            </Card>
          )}
          {canManage && (
            <p className="text-xs text-muted-foreground">
              Delete the latest version:{" "}
              <button type="button" className="underline underline-offset-2" onClick={() => setDeleting(latest)}>{latest.version}</button>. Everyone then gets the one before it.
            </p>
          )}
        </div>
      )}

      {canManage && <UploadDialog open={uploading} onOpenChange={setUploading} onUploaded={() => qc.invalidateQueries({ queryKey: KEY })} />}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Delete version ${deleting?.version ?? ""}?`}
        description="The zip is deleted from the server and no one can download it any more. Extensions already installed keep working."
        confirmLabel="Delete"
        destructive
        onConfirm={async () => {
          if (!deleting) return;
          try {
            await api.delete(`/extension/releases/${deleting.id}`);
            toast.success(`Version ${deleting.version} deleted`);
            qc.invalidateQueries({ queryKey: KEY });
          } catch (err) {
            toast.error(errorText(err, "Could not delete the version"));
            throw err;
          }
        }}
      />
    </>
  );
}

function Releases({ rows, canManage, onDelete }: { rows: ExtensionRelease[]; canManage: boolean; onDelete: (r: ExtensionRelease) => void }) {
  return (
    <Table>
      <THead>
        <TR>
          <TH>Version</TH>
          <TH>Uploaded</TH>
          <TH className="text-right">Size</TH>
          <TH>Notes</TH>
          <TH className="text-right">Actions</TH>
        </TR>
      </THead>
      <TBody>
        {rows.map((r) => (
          <TR key={r.id}>
            <TD className="font-mono text-xs">{r.version}</TD>
            <TD className="whitespace-nowrap">{formatDateTime(r.created_at)}</TD>
            <TD className="text-right tabular whitespace-nowrap">{formatSize(r.size)}</TD>
            <TD className="max-w-md truncate" title={r.notes ?? undefined}>{r.notes ?? "—"}</TD>
            <TD>
              <div className="flex justify-end gap-1">
                <Button variant="ghost" size="sm" asChild>
                  <a href={href(r)} download><Download /> Download</a>
                </Button>
                {canManage && (
                  <Button variant="ghost" size="sm" aria-label={`Delete version ${r.version}`} onClick={() => onDelete(r)}><Trash2 /></Button>
                )}
              </div>
            </TD>
          </TR>
        ))}
      </TBody>
    </Table>
  );
}

function UploadDialog({ open, onOpenChange, onUploaded }: { open: boolean; onOpenChange: (o: boolean) => void; onUploaded: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<string | undefined>();

  const close = (o: boolean) => {
    if (!o) {
      setFile(null);
      setNotes("");
      setError(undefined);
    }
    onOpenChange(o);
  };

  const upload = useMutation({
    mutationFn: () => {
      const form = new FormData();
      form.set("file", file as File);
      if (notes.trim()) form.set("notes", notes.trim());
      return api.post<ExtensionRelease>("/extension/releases", form);
    },
    onSuccess: (r) => {
      toast.success(`Version ${r.version} uploaded`);
      onUploaded();
      close(false);
    },
    onError: (err) => setError(errorText(err, "Upload failed")),
  });

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Upload a new version</DialogTitle>
          <DialogDescription>
            The zip made by <code>npm run pack</code> in the BidExtension folder. Its version is read from manifest.json, so raise the version there before packing.
          </DialogDescription>
        </DialogHeader>
        <form
          className="flex flex-col gap-4"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            if (file) upload.mutate();
          }}
        >
          <FormField id="extension_file" label="Extension zip" error={error} required>
            <input
              ref={input}
              id="extension_file"
              type="file"
              accept=".zip,application/zip"
              className="text-sm file:mr-3 file:rounded-md file:border file:border-input file:bg-card file:px-3 file:py-1.5 file:text-sm"
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null);
                setError(undefined);
              }}
            />
          </FormField>
          <FormField id="extension_notes" label="What changed (optional)">
            <Textarea id="extension_notes" value={notes} maxLength={2000} onChange={(e) => setNotes(e.target.value)} placeholder="Shown to everyone above the Download button" />
          </FormField>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => close(false)}>Cancel</Button>
            <Button type="submit" loading={upload.isPending} disabled={!file}><Upload /> Upload</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
