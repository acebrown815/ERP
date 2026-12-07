"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Upload } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import type { DevImport, DevImportSource } from "@/lib/types";

// What each field was read from, in the order shown.
const FIELDS: [string, string][] = [
  ["email", "Email"],
  ["name", "Name"],
  ["first_name", "First name"],
  ["last_name", "Last name"],
  ["title", "Job title"],
  ["company", "Company"],
  ["location", "Location"],
  ["city", "City"],
  ["country", "Country"],
  ["linkedin_url", "LinkedIn"],
  ["headline", "Headline"],
  ["website", "Website"],
];

const plural = (n: number, word: string) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

/** Developers from a CSV file (a ContactOut export, or any list with an email column), added to the shared list:
 * a preview first, then the import. Anyone already in the list is skipped. */
export function ImportDevelopersDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const [file, setFile] = useState<{ name: string; text: string } | null>(null);
  const [source, setSource] = useState<DevImportSource>("contactout");
  const [label, setLabel] = useState("");
  const [location, setLocation] = useState("");
  const [result, setResult] = useState<DevImport | null>(null);
  const run = useMutation({
    mutationFn: (commit: boolean) =>
      api.post<DevImport>("/dev-search/candidates/import", { csv: file?.text ?? "", source, label, location, commit }),
    onSuccess: (r) => {
      setResult(r);
      if (r.committed) {
        void qc.invalidateQueries({ queryKey: ["dev-search"] });
        toast.success(`${plural(r.new, "developer")} added`, {
          description: r.already ? `${r.already.toLocaleString()} were already in the list.` : undefined,
        });
        onClose();
      }
    },
    onError: (err) => {
      setResult(null);
      toast.error(err instanceof ApiError ? err.errors[0]?.message ?? err.message : "Could not read the file");
    },
  });
  // Any change to what's sent needs a new preview.
  const changed = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    setResult(null);
  };

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide className="max-w-3xl grid-cols-[minmax(0,1fr)]">
        <DialogHeader>
          <DialogTitle>Upload developers from a CSV file</DialogTitle>
          <DialogDescription>
            For example people exported from ContactOut&apos;s website. They&apos;re added to this list for the whole team. Rows need an email; anyone already
            in the list (the same email or LinkedIn profile) is skipped, so uploading the same file twice adds nothing.
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex cursor-pointer items-center gap-2 rounded-md border bg-card px-3 py-2 text-sm font-medium hover:bg-muted">
            <Upload className="size-4" aria-hidden /> {file ? "Choose another file" : "Choose a CSV file"}
            <input
              type="file"
              accept=".csv,text/csv"
              className="sr-only"
              aria-label="CSV file"
              onChange={async (e) => {
                const f = e.target.files?.[0];
                e.target.value = "";
                if (!f) return;
                setFile({ name: f.name, text: await f.text() });
                if (!label) setLabel(f.name.replace(/\.csv$/i, "").slice(0, 200));
                setResult(null);
              }}
            />
          </label>
          {file && <span className="min-w-0 truncate text-sm text-muted-foreground">{file.name}</span>}
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="import_source">Where they&apos;re from</Label>
            <Select id="import_source" value={source} onChange={(e) => changed(setSource)(e.target.value as DevImportSource)}>
              <option value="contactout">ContactOut</option>
              <option value="csv">Another list</option>
            </Select>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="import_label">Skill / list name</Label>
            <Input id="import_label" maxLength={200} placeholder="e.g. React developers" value={label} onChange={(e) => changed(setLabel)(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="import_location">Location (optional)</Label>
            <Input id="import_location" maxLength={200} placeholder="e.g. Germany" value={location} onChange={(e) => changed(setLocation)(e.target.value)} />
          </div>
        </div>
        <p className="text-xs text-muted-foreground">
          The skill and location become the list&apos;s <strong>Skill</strong> and <strong>Searched location</strong> filters for these developers. Columns are
          found by name: Email (or Personal / Work Email), Name (or First and Last Name), Job Title, Company, Location, LinkedIn URL…
        </p>

        {result && <Preview result={result} />}

        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          {!result ? (
            <Button loading={run.isPending} disabled={!file} onClick={() => run.mutate(false)}>Preview</Button>
          ) : (
            <Button loading={run.isPending} disabled={!result.new} onClick={() => run.mutate(true)}>
              <Upload /> Add {plural(result.new, "developer")}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Preview({ result: r }: { result: DevImport }) {
  const columns = FIELDS.filter(([f]) => r.columns[f]);
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm">
        <strong className="tabular">{r.rows.toLocaleString()}</strong> rows: <span className="text-success">{r.new.toLocaleString()} new</span>
        {r.already > 0 && <>, {r.already.toLocaleString()} already in the list</>}
        {r.duplicates > 0 && <>, {r.duplicates.toLocaleString()} in the file twice</>}
        {r.errors.length > 0 && <>, <span className="text-destructive">{plural(r.errors.length, "row")} skipped</span></>}.
      </p>
      <p className="text-xs text-muted-foreground">
        Read from: {columns.map(([f, name], i) => <span key={f}>{i > 0 && " · "}{name} ← <em>{r.columns[f]}</em></span>)}
      </p>
      {r.errors.length > 0 && (
        <ul className="max-h-24 overflow-y-auto rounded-md border border-destructive/30 bg-destructive/5 p-2 text-xs">
          {r.errors.map((e) => <li key={e.line}><span className="font-medium">Row {e.line}:</span> {e.message}</li>)}
        </ul>
      )}
      {r.preview.length > 0 && (
        <div className="max-h-64 overflow-auto rounded-md border">
          <Table>
            <THead>
              <TR><TH>Row</TH><TH>Name</TH><TH>Email</TH><TH>Title</TH><TH>Company</TH><TH>Location</TH></TR>
            </THead>
            <TBody>
              {r.preview.map((p) => (
                <TR key={p.line}>
                  <TD className="tabular text-muted-foreground">{p.line}</TD>
                  <TD className="max-w-40 truncate">{p.linkedin_url ? <a className="hover:underline" href={p.linkedin_url} target="_blank" rel="noreferrer">{p.name ?? "—"}</a> : p.name ?? "—"}</TD>
                  <TD className="max-w-48 truncate">{p.email}</TD>
                  <TD className="max-w-40 truncate">{p.title ?? "—"}</TD>
                  <TD className="max-w-32 truncate">{p.company ?? "—"}</TD>
                  <TD className="max-w-32 truncate">{p.location ?? "—"}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
          {r.new > r.preview.length && <p className="border-t px-3 py-1.5 text-xs text-muted-foreground">The first {r.preview.length} of {r.new.toLocaleString()} new ones.</p>}
        </div>
      )}
    </div>
  );
}
