"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Download, Upload } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { download, KIND, type Kind, money, StatusBadge, templateCsv } from "@/components/platform-bids/shared";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import type { PlatformBidImport, PlatformBidOptions } from "@/lib/types";

/** Bids from a CSV file: a preview first, then the import. (A tab of the bids sheet set to a platform comes in by
 * itself, each time the sheet is read: Bidding → Bidding Sheets.) */
export function ImportDialog({ options, onClose }: { options: PlatformBidOptions; onClose: () => void }) {
  const qc = useQueryClient();
  const [file, setFile] = useState<{ name: string; text: string } | null>(null);
  const [result, setResult] = useState<PlatformBidImport | null>(null);
  const run = useMutation({
    mutationFn: (commit: boolean) => api.post<PlatformBidImport>("/platform-bids/import", { csv: file?.text ?? "", commit }),
    onSuccess: (r) => {
      setResult(r);
      if (r.committed) {
        qc.invalidateQueries({ queryKey: ["platform-bids"] });
        toast.success(`${r.created} added, ${r.updated} updated${r.errors.length ? `, ${r.errors.length} problems skipped` : ""}`);
        onClose();
      }
    },
    onError: (err) => {
      setResult(null);
      toast.error(err instanceof ApiError ? err.errors[0]?.message ?? err.message : "Could not read it");
    },
  });
  const importable = result ? result.created + result.updated : 0;

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide className="max-w-3xl grid-cols-[minmax(0,1fr)]">
        <DialogHeader>
          <DialogTitle>Import bids from a CSV file</DialogTitle>
          <DialogDescription>
            Use the template&apos;s columns, the same fields as the form. Rows already imported are updated, not added twice: the same job link, or the
            same title and date. To keep bids in the bids sheet instead, give them their own tab and set its platform under Bidding → Bidding Sheets.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex cursor-pointer items-center gap-2 rounded-md border bg-card px-3 py-2 text-sm font-medium hover:bg-muted">
            <Upload className="size-4" aria-hidden /> {file ? "Choose another file" : "Choose a CSV file"}
            <input type="file" accept=".csv,text/csv" className="sr-only" aria-label="CSV file" onChange={async (e) => {
              const f = e.target.files?.[0];
              if (f) {
                setFile({ name: f.name, text: await f.text() });
                setResult(null);
              }
            }} />
          </label>
          {file && <span className="text-sm text-muted-foreground">{file.name}</span>}
          <Button variant="ghost" size="sm" className="ml-auto" onClick={() => download("bids-template.csv", templateCsv(options.columns))}>
            <Download /> Template
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">From Excel or Google Sheets: File → Download → CSV. The first row must be the column names.</p>

        {result && <Preview result={result} />}

        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          {!result ? (
            <Button loading={run.isPending} disabled={!file} onClick={() => run.mutate(false)}>Preview</Button>
          ) : (
            <Button loading={run.isPending} disabled={!importable} onClick={() => run.mutate(true)}>
              Import {importable} bid{importable === 1 ? "" : "s"}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Preview({ result: r }: { result: PlatformBidImport }) {
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm">
        <strong className="tabular">{r.rows}</strong> rows: <span className="text-success">{r.created} new</span>, {r.updated} to update, {r.unchanged} unchanged
        {r.errors.length > 0 && <>, <span className="text-destructive">{r.errors.length} problem{r.errors.length === 1 ? "" : "s"}</span> (those rows are skipped)</>}.
      </p>
      {r.errors.length > 0 && (
        <ul className="max-h-32 overflow-y-auto rounded-md border border-destructive/30 bg-destructive/5 p-2 text-xs">
          {r.errors.map((e, i) => <li key={i}><span className="font-medium">Row {e.line}:</span> {e.message}</li>)}
        </ul>
      )}
      {r.preview.length > 0 && (
        <div className="max-h-64 overflow-auto rounded-md border">
          <Table>
            <THead>
              <TR><TH>Row</TH><TH>Date</TH><TH>Platform</TH><TH>Job</TH><TH>Type</TH><TH className="text-right">Amount</TH><TH>Status</TH><TH /></TR>
            </THead>
            <TBody>
              {r.preview.map((p) => (
                <TR key={String(p.line)}>
                  <TD className="tabular text-muted-foreground">{String(p.line)}</TD>
                  <TD className="tabular whitespace-nowrap">{String(p.bid_date)}</TD>
                  <TD>{String(p.platform_name)}</TD>
                  <TD className="max-w-56 truncate">{String(p.title)}</TD>
                  <TD>{KIND[p.kind as Kind] ?? String(p.kind)}</TD>
                  <TD className="tabular whitespace-nowrap text-right">{money(p.amount as string | null, String(p.currency), String(p.rate_type))}</TD>
                  <TD><StatusBadge status={String(p.status)} /></TD>
                  <TD className="text-xs text-muted-foreground">{p.action === "create" ? "New" : p.action === "update" ? "Update" : "No change"}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
        </div>
      )}
    </div>
  );
}
