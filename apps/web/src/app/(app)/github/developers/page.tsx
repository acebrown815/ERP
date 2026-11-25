"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Download, FileSpreadsheet, Search, SlidersHorizontal, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState, type InputHTMLAttributes } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { DataTable } from "@/components/erp/data-table";
import { PageHeader } from "@/components/erp/page-header";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Checkbox, Input, Select } from "@/components/ui/input";
import { Badge, Card, CardContent, Label } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import type { DevCandidate, DevEmailSources, DevExportedTo, DevFacets, DevMark, DevMarkStatus, DevStatusCounts, Page, SheetExport, SheetWebhook } from "@/lib/types";
import { cn, formatDateTime } from "@/lib/utils";

// Each person's status for a developer, in the order outreach goes.
const STATUSES: { value: DevMarkStatus; label: string; variant: "muted" | "default" | "success" | "destructive" }[] = [
  { value: "seen", label: "Seen", variant: "muted" },
  { value: "contacted", label: "Contacted", variant: "default" },
  { value: "replied", label: "Replied", variant: "success" },
  { value: "not_fit", label: "Not a fit", variant: "destructive" },
];
const STATUS = Object.fromEntries(STATUSES.map((s) => [s.value, s])) as Record<DevMarkStatus, (typeof STATUSES)[number]>;

/** " (1,234)" after a dropdown option, once the count is known. */
const withCount = (n: number | undefined) => (n === undefined ? "" : ` (${n.toLocaleString()})`);

/** Everyone's marks on one developer: the latest, and the rest on hover. */
function TeamMarks({ marks }: { marks: DevMark[] }) {
  const others = marks.filter((m) => !m.mine);
  if (!others.length) return <span className="block text-xs text-muted-foreground">No one else yet</span>;
  const [last, ...rest] = others;
  const title = others.map((m) => `${m.name}: ${STATUS[m.status].label}, ${formatDateTime(m.updated_at)}`).join("\n");
  return (
    <span className="block truncate text-xs text-muted-foreground" title={title}>
      {last!.name}: {STATUS[last!.status].label}
      {rest.length > 0 && ` +${rest.length}`}
    </span>
  );
}

/** The sheets a developer was exported to, by anyone: the latest, and the rest on hover. */
function ExportedTo({ exports }: { exports: DevExportedTo[] }) {
  if (!exports.length) return null;
  const [last, ...rest] = exports;
  const title = exports.map((e) => `${e.label} (${e.mine ? "you" : e.user_name}), ${formatDateTime(e.exported_at)}`).join("\n");
  return (
    <span className="flex min-w-0 items-center gap-1 text-xs text-muted-foreground" title={title}>
      <FileSpreadsheet className="size-3 shrink-0" aria-hidden />
      <span className="truncate">{last!.label}{rest.length > 0 && ` +${rest.length}`}</span>
    </span>
  );
}

const EXPORTED = [
  { value: "", label: "Exported or not" },
  { value: "none", label: "Not exported by anyone" },
  { value: "not_me", label: "Not exported by me" },
  { value: "any", label: "Exported by anyone" },
  { value: "me", label: "Exported by me" },
];

const PAGE_SIZES = [50, 100, 200];
const SORTS = [
  { value: "newest", label: "Newest first" },
  { value: "oldest", label: "Oldest first" },
  { value: "followers", label: "Most followers" },
  { value: "repos", label: "Most repositories" },
  { value: "name", label: "Name (A–Z)" },
];
type EmailSource = "" | "profile" | "commit";
const SOURCES: { value: EmailSource; label: string; hint: string }[] = [
  { value: "", label: "All emails", hint: "Every developer" },
  { value: "profile", label: "Public on profile", hint: "The email is shown publicly on their GitHub profile" },
  { value: "commit", label: "From a commit", hint: "Not public on their profile: taken from one of their public commits" },
];
// Filters kept in the address (shareable, survive a reload). Values are strings; "" = not set.
const FILTER_KEYS = ["q", "keyword", "location", "email_source", "status", "status_by", "exported", "lives_in", "min_followers", "min_repos", "hireable", "has_website", "added_from", "added_to"] as const;
const MORE_KEYS = ["lives_in", "min_followers", "min_repos", "hireable", "has_website", "added_from", "added_to"] as const;
type FilterKey = (typeof FILTER_KEYS)[number];
type Filters = Record<FilterKey, string>;

/** One line of text, cut to its cell's width; the whole text shows on hover. A link when given `href`. */
function Clip({ text, href, className, title, newTab = true }: { text: string; href?: string; className?: string; title?: string; newTab?: boolean }) {
  const cls = cn("block truncate", className);
  return href ? (
    <a className={cn(cls, "hover:underline")} href={href} title={title ?? text} {...(newTab ? { target: "_blank", rel: "noreferrer" } : {})}>{text}</a>
  ) : (
    <span className={cls} title={title ?? text}>{text}</span>
  );
}

/** A text box that reports what's typed once typing pauses, so a list of thousands isn't asked for on every key. */
function TypingInput({ value, onChange, delay = 350, ...props }: { value: string; onChange: (v: string) => void; delay?: number } & Omit<InputHTMLAttributes<HTMLInputElement>, "value" | "onChange">) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  useEffect(() => {
    if (text === value) return;
    const t = setTimeout(() => onChange(text), delay);
    return () => clearTimeout(t);
  }, [text]); // eslint-disable-line react-hooks/exhaustive-deps
  return <Input value={text} onChange={(e) => setText(e.target.value)} {...props} />;
}

function Developers() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const filters = Object.fromEntries(FILTER_KEYS.map((k) => [k, params.get(k) ?? ""])) as Filters;
  const sort = params.get("sort") || "newest";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const pageSize = PAGE_SIZES.includes(Number(params.get("page_size"))) ? Number(params.get("page_size")) : PAGE_SIZES[0]!;
  const moreActive = MORE_KEYS.filter((k) => filters[k]).length;
  const [moreOpen, setMoreOpen] = useState(moreActive > 0);

  /** Changes filters in the address; any change but the page goes back to page 1. */
  const set = (patch: Partial<Filters & { sort: string; page: string; page_size: string }>) => {
    const next = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(patch)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    if (!("page" in patch)) next.delete("page");
    const qs = next.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  };
  const clearAll = () => router.replace(pathname, { scroll: false });

  const query = Object.fromEntries(Object.entries(filters).filter(([, v]) => v)) as Partial<Filters>;
  const others = Object.fromEntries(Object.entries(query).filter(([k]) => k !== "email_source"));
  const byMe = filters.status_by === "me";
  const queryKey = JSON.stringify([query, sort]);

  // Developers ticked (kept across pages), or every developer matching the filters.
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [allMatching, setAllMatching] = useState(false);
  const [confirmAll, setConfirmAll] = useState<DevMarkStatus | "clear" | null>(null);
  useEffect(() => {
    setSelected(new Set());
    setAllMatching(false);
  }, [queryKey]);
  const unselect = () => {
    setSelected(new Set());
    setAllMatching(false);
  };

  const qc = useQueryClient();
  const mark = useMutation({
    mutationFn: ({ status, ids, all }: { status: DevMarkStatus | null; ids?: string[]; all?: boolean }) =>
      api.post<{ updated: number }>("/dev-search/candidates/status", all ? { status, all_matching: true } : { status, ids }, all ? { query } : {}),
    onSuccess: (r, v) => {
      const n = `${r.updated.toLocaleString()} developer${r.updated === 1 ? "" : "s"}`;
      toast.success(v.status ? `${n} marked ${STATUS[v.status].label}` : `Your status cleared on ${n}`);
      if ((v.ids?.length ?? 0) > 1 || v.all) unselect();
      void qc.invalidateQueries({ queryKey: ["dev-search"] });
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not change the status"),
  });
  // Export to one of my sheets: the ticked developers, or every match.
  const [exportOpen, setExportOpen] = useState(false);
  const [exportTo, setExportTo] = useState("");
  const webhooks = useQuery({ queryKey: ["dev-search", "webhooks"], queryFn: () => api.get<SheetWebhook[]>("/dev-search/webhooks"), enabled: exportOpen });
  useEffect(() => {
    if (!exportTo && webhooks.data?.[0]) setExportTo(webhooks.data[0].id);
  }, [webhooks.data, exportTo]);
  const sendExport = useMutation({
    mutationFn: () =>
      api.post<SheetExport>(
        "/dev-search/exports",
        allMatching ? { webhook_id: exportTo, all_matching: true } : { webhook_id: exportTo, ids: [...selected] },
        allMatching ? { query } : {},
      ),
    onSuccess: (e) => {
      toast.success(`Sending ${e.total.toLocaleString()} developer${e.total === 1 ? "" : "s"} to "${e.webhook_label}"`, {
        description: "The server sends them in batches. Follow it under GitHub → My Sheets.",
        action: { label: "View", onClick: () => router.push("/github/sheets") },
      });
      unselect();
      void qc.invalidateQueries({ queryKey: ["dev-search"] });
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not start the export"),
  });

  const apply = (status: DevMarkStatus | null) => {
    if (allMatching) setConfirmAll(status ?? "clear");
    else mark.mutate({ status, ids: [...selected] });
  };
  const list = useQuery({
    queryKey: ["dev-search", "candidates", query, sort, page, pageSize],
    queryFn: () => api.get<Page<DevCandidate>>("/dev-search/candidates", { ...query, sort, page, page_size: pageSize }),
    placeholderData: keepPreviousData,
    refetchInterval: 30000,
  });
  // Counts on the email-source buttons, for the other filters as they are.
  const sources = useQuery({
    queryKey: ["dev-search", "email-sources", others],
    queryFn: () => api.get<DevEmailSources>("/dev-search/candidates/email-sources", others),
    placeholderData: keepPreviousData,
    refetchInterval: 30000,
  });
  // Counts in the status dropdown (by anyone, and mine), for the other filters as they are.
  const othersButStatus = Object.fromEntries(Object.entries(query).filter(([k]) => k !== "status" && k !== "status_by"));
  const countsBy = (by: "anyone" | "me") => ({
    queryKey: ["dev-search", "status-counts", by, othersButStatus],
    queryFn: () => api.get<DevStatusCounts>("/dev-search/candidates/status-counts", { ...othersButStatus, status_by: by }),
    placeholderData: keepPreviousData,
    refetchInterval: 30000,
  });
  const anyoneCounts = useQuery(countsBy("anyone"));
  const myCounts = useQuery(countsBy("me"));
  const facets = useQuery({ queryKey: ["dev-search", "facets"], queryFn: () => api.get<DevFacets>("/dev-search/candidates/facets"), refetchInterval: 60000 });
  const exportQs = new URLSearchParams({ ...(query as Record<string, string>), sort });
  const count = (s: EmailSource) => (sources.data ? (s === "" ? sources.data.profile + sources.data.commit : sources.data[s]) : undefined);
  const anyFilter = Object.keys(query).some((k) => k !== "status_by");
  const pageIds = useMemo(() => (list.data?.items ?? []).map((c) => c.id), [list.data]);
  const pageAllTicked = pageIds.length > 0 && pageIds.every((id) => selected.has(id));
  const toggle = (ids: string[], on: boolean) => {
    setAllMatching(false);
    setSelected((s) => {
      const next = new Set(s);
      for (const id of ids) {
        if (on) next.add(id);
        else next.delete(id);
      }
      return next;
    });
  };
  const total = list.data?.total ?? 0;
  const selectedCount = allMatching ? total : selected.size;

  // Columns sharing the page's width (fitWidth): Developer and Email take what the others leave.
  const columns = useMemo<ColumnDef<DevCandidate, unknown>[]>(
    () => [
      {
        id: "select",
        size: 52,
        header: () => (
          <Checkbox
            className="block size-[18px] cursor-pointer"
            aria-label="Tick every developer on this page"
            title="Tick every developer on this page"
            checked={allMatching || pageAllTicked}
            onChange={(e) => toggle(pageIds, e.target.checked)}
          />
        ),
        cell: ({ row: { original: c } }) => (
          <Checkbox
            className="block size-[18px] cursor-pointer"
            aria-label={`Tick ${c.login}`}
            checked={allMatching || selected.has(c.id)}
            onChange={(e) => toggle([c.id], e.target.checked)}
          />
        ),
      },
      {
        header: "Developer",
        id: "developer",
        cell: ({ row: { original: c } }) => (
          <div className="min-w-0">
            <div className="flex min-w-0 items-center gap-1.5">
              <Clip className="font-medium" text={c.name ?? c.login} href={c.profile_url} />
              {c.hireable && <Badge variant="success" className="shrink-0" title="Marked as available for hire on GitHub">Hireable</Badge>}
            </div>
            <Clip className="text-xs text-muted-foreground" text={`@${c.login}${c.company ? ` · ${c.company}` : ""}`} />
            {c.blog && (
              <Clip className="text-xs text-muted-foreground" text={c.blog.replace(/^https?:\/\//, "")} href={/^https?:\/\//.test(c.blog) ? c.blog : `https://${c.blog}`} />
            )}
          </div>
        ),
      },
      {
        header: "Email",
        id: "email",
        cell: ({ row: { original: c } }) => (
          <div className="min-w-0">
            <Clip text={c.email} href={`mailto:${c.email}`} newTab={false} />
            <p className="mt-0.5 text-xs">
              {c.email_commit_url ? (
                <a href={c.email_commit_url} target="_blank" rel="noreferrer" title="Not public on their profile: taken from one of their public commits. Opens the commit.">
                  <Badge variant="warning">From a commit ↗</Badge>
                </a>
              ) : (
                <Badge variant="success" title="Shown publicly on their GitHub profile">Public on profile</Badge>
              )}
            </p>
          </div>
        ),
      },
      {
        header: "Status",
        id: "status",
        size: 160,
        cell: ({ row: { original: c } }) => (
          <div className="min-w-0 space-y-1">
            <Select
              className={cn("h-7 w-full px-2 text-xs", !c.my_status && "text-muted-foreground")}
              value={c.my_status ?? ""}
              disabled={mark.isPending}
              onChange={(e) => mark.mutate({ status: (e.target.value || null) as DevMarkStatus | null, ids: [c.id] })}
              aria-label={`My status for ${c.login}`}
              title="Your status for this developer (everyone sees it)"
            >
              <option value="">My status: none</option>
              {STATUSES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
            </Select>
            <TeamMarks marks={c.marks} />
            <ExportedTo exports={c.exports} />
          </div>
        ),
      },
      { header: "Location", id: "location", size: 140, cell: ({ row: { original: c } }) => <Clip text={c.location ?? "—"} /> },
      {
        header: "GitHub",
        id: "stats",
        size: 120,
        cell: ({ row: { original: c } }) => (
          <div className="min-w-0 text-xs text-muted-foreground tabular">
            <Clip text={`${c.public_repos.toLocaleString()} repos`} />
            <Clip text={`${c.followers.toLocaleString()} followers`} />
          </div>
        ),
      },
      {
        header: "Found by",
        id: "found_by",
        size: 180,
        cell: ({ row: { original: c } }) => (
          <div className="min-w-0">
            <Clip text={c.found_by_name ?? "—"} />
            <Clip className="text-xs text-muted-foreground" text={`${c.found_location} · ${c.found_keyword}`} title={`${c.found_location} · ${c.found_keyword}, ${formatDateTime(c.created_at)}`} />
          </div>
        ),
      },
    ],
    [selected, allMatching, pageAllTicked, pageIds, mark],
  );

  return (
    <>
      <PageHeader
        title="GitHub Developers"
        description="Every developer found by anyone's GitHub search, shared with the whole team. Mark where you are with each one (seen, contacted, …): everyone sees everyone's status."
        actions={<Button asChild><Link href="/github/searches"><Search /> Search GitHub</Link></Button>}
      />
      <Card className="min-w-0">
        <div className="flex flex-col gap-3 border-b p-4">
          <div className="flex flex-wrap items-center gap-3">
            <div className="relative min-w-0 flex-1 basis-64">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
              <TypingInput
                className="pl-8"
                placeholder='Search name, email, company, bio, location… (several words, or "a phrase")'
                value={filters.q}
                onChange={(v) => set({ q: v.trim() })}
                aria-label="Search developers"
              />
            </div>
            <Select className="w-full sm:w-48" value={sort} onChange={(e) => set({ sort: e.target.value === "newest" ? "" : e.target.value })} aria-label="Sort">
              {SORTS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
            </Select>
            <Button variant="outline" asChild><a href={`/api/v1/dev-search/candidates/export?${exportQs}`} download title="Every developer matching the filters, as a spreadsheet"><Download /> CSV</a></Button>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Select className="w-full sm:w-48" value={filters.keyword} onChange={(e) => set({ keyword: e.target.value })} aria-label="Skill">
              <option value="">Any skill</option>
              {facets.data?.keywords.map((f) => <option key={f.value} value={f.value}>{f.value} ({f.count.toLocaleString()})</option>)}
            </Select>
            <Select className="w-full sm:w-52" value={filters.location} onChange={(e) => set({ location: e.target.value })} aria-label="Searched location">
              <option value="">Any searched location</option>
              {facets.data?.locations.map((f) => <option key={f.value} value={f.value}>{f.value} ({f.count.toLocaleString()})</option>)}
            </Select>
            <Select
              className="w-full sm:w-48"
              value={filters.email_source}
              onChange={(e) => set({ email_source: e.target.value })}
              aria-label="Where the email comes from"
              title={SOURCES.find((s) => s.value === filters.email_source)?.hint}
            >
              {SOURCES.map((s) => (
                <option key={s.value || "all"} value={s.value} title={s.hint}>
                  {s.label}{withCount(count(s.value))}
                </option>
              ))}
            </Select>
            <Select
              className="w-full sm:w-56"
              value={filters.status ? `${byMe ? "me" : "anyone"}:${filters.status}` : ""}
              onChange={(e) => {
                const [by, status] = e.target.value ? e.target.value.split(":") : ["", ""];
                set({ status, status_by: by === "me" ? "me" : "" });
              }}
              aria-label="Status"
              title="Your own status, or anyone's on the team"
            >
              <option value="">Any status</option>
              {(["anyone", "me"] as const).map((by) => {
                const counts = by === "me" ? myCounts.data : anyoneCounts.data;
                return (
                  <optgroup key={by} label={by === "me" ? "My status" : "Status by anyone"}>
                    <option value={`${by}:none`}>{by === "me" ? "Not marked by me" : "Not marked by anyone"}{withCount(counts?.none)}</option>
                    {STATUSES.map((s) => (
                      <option key={s.value} value={`${by}:${s.value}`}>
                        {s.label}{by === "me" ? " by me" : ""}{withCount(counts?.[s.value])}
                      </option>
                    ))}
                  </optgroup>
                );
              })}
            </Select>
            <Select className="w-full sm:w-52" value={filters.exported} onChange={(e) => set({ exported: e.target.value })} aria-label="Exported to a sheet" title="Whether they were sent to a Google Sheet">
              {EXPORTED.map((o) => <option key={o.value || "all"} value={o.value}>{o.label}</option>)}
            </Select>
            <Button variant={moreOpen || moreActive ? "secondary" : "outline"} aria-expanded={moreOpen} onClick={() => setMoreOpen((o) => !o)}>
              <SlidersHorizontal /> More filters{moreActive > 0 && <Badge className="ml-1">{moreActive}</Badge>}
            </Button>
            {anyFilter && <Button variant="ghost" onClick={clearAll}><X /> Clear filters</Button>}
          </div>

          {moreOpen && (
            <div className="grid gap-3 rounded-md border bg-muted/30 p-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="flex flex-col gap-1">
                <Label htmlFor="lives_in">Lives in</Label>
                <TypingInput id="lives_in" placeholder="e.g. Austin, Berlin" value={filters.lives_in} onChange={(v) => set({ lives_in: v.trim() })} />
              </div>
              <div className="flex flex-col gap-1">
                <Label htmlFor="min_followers">At least … followers</Label>
                <TypingInput id="min_followers" type="number" min={0} inputMode="numeric" placeholder="0" value={filters.min_followers} onChange={(v) => set({ min_followers: Number(v) > 0 ? String(Math.floor(Number(v))) : "" })} />
              </div>
              <div className="flex flex-col gap-1">
                <Label htmlFor="min_repos">At least … repositories</Label>
                <TypingInput id="min_repos" type="number" min={0} inputMode="numeric" placeholder="0" value={filters.min_repos} onChange={(v) => set({ min_repos: Number(v) > 0 ? String(Math.floor(Number(v))) : "" })} />
              </div>
              <div className="flex flex-col justify-end gap-2">
                <label className="flex items-center gap-2 text-sm">
                  <Checkbox checked={filters.hireable === "true"} onChange={(e) => set({ hireable: e.target.checked ? "true" : "" })} /> Hireable only
                </label>
                <label className="flex items-center gap-2 text-sm">
                  <Checkbox checked={filters.has_website === "true"} onChange={(e) => set({ has_website: e.target.checked ? "true" : "" })} /> Has a website
                </label>
              </div>
              <div className="flex flex-col gap-1">
                <Label htmlFor="added_from">Added from</Label>
                <Input id="added_from" type="date" value={filters.added_from} max={filters.added_to || undefined} onChange={(e) => set({ added_from: e.target.value })} />
              </div>
              <div className="flex flex-col gap-1">
                <Label htmlFor="added_to">Added to</Label>
                <Input id="added_to" type="date" value={filters.added_to} min={filters.added_from || undefined} onChange={(e) => set({ added_to: e.target.value })} />
              </div>
            </div>
          )}

        </div>

        {selectedCount === 0 && (
          <p className="border-b px-4 py-2 text-xs text-muted-foreground">
            Tick developers in the first column (or the box in its heading for the whole page) to set your status on them together.
          </p>
        )}
        {selectedCount > 0 && (
          <div className="flex flex-wrap items-center gap-2 border-b bg-muted/40 px-4 py-2 text-sm" role="toolbar" aria-label="Change the status of the ticked developers">
            <span className="font-medium tabular">{selectedCount.toLocaleString()} selected</span>
            {!allMatching && pageAllTicked && total > selected.size && (
              <button type="button" className="text-primary underline" onClick={() => setAllMatching(true)}>
                Select all {total.toLocaleString()} matching
              </button>
            )}
            <span className="text-muted-foreground">· Set my status:</span>
            {STATUSES.map((s) => (
              <Button key={s.value} size="sm" variant="outline" disabled={mark.isPending} onClick={() => apply(s.value)}>
                {s.label}
              </Button>
            ))}
            <Button size="sm" variant="ghost" disabled={mark.isPending} onClick={() => apply(null)}>Clear my status</Button>
            <span className="text-muted-foreground">·</span>
            <Button size="sm" onClick={() => setExportOpen(true)}><FileSpreadsheet /> Export to sheet</Button>
            <Button size="sm" variant="ghost" className="ml-auto" onClick={unselect}><X /> Unselect</Button>
          </div>
        )}
        <CardContent className="p-0">
          <DataTable
            fitWidth
            columns={columns}
            data={list.data?.items}
            isLoading={list.isLoading}
            error={list.error}
            onRetry={() => list.refetch()}
            getRowId={(c) => c.id}
            empty={
              <p className="py-8 text-center text-sm text-muted-foreground">
                {anyFilter ? <>No developers match. <button type="button" className="underline" onClick={clearAll}>Clear the filters</button>.</> : <>No developers yet. <Link className="underline" href="/github/searches">Start a search</Link>.</>}
              </p>
            }
            pagination={
              list.data
                ? {
                    page,
                    pageSize,
                    total: list.data.total,
                    noun: anyFilter ? (list.data.total === 1 ? "developer matches" : "developers match") : list.data.total === 1 ? "developer" : "developers",
                    onPageChange: (p) => set({ page: p > 1 ? String(p) : "" }),
                    pageSizes: PAGE_SIZES,
                    onPageSizeChange: (s) => set({ page_size: s === PAGE_SIZES[0] ? "" : String(s) }),
                  }
                : undefined
            }
          />
        </CardContent>
      </Card>
      <ConfirmDialog
        open={confirmAll !== null}
        onOpenChange={(o) => !o && setConfirmAll(null)}
        title={confirmAll === "clear" ? "Clear your status on all of them?" : `Mark all as ${confirmAll ? STATUS[confirmAll].label : ""}?`}
        description={
          <p>
            This changes <strong>your</strong> status on every one of the {total.toLocaleString()} developers matching the filters, not only this page. Others&apos; statuses stay as they are.
          </p>
        }
        confirmLabel={confirmAll === "clear" ? "Clear my status" : `Mark ${total.toLocaleString()}`}
        destructive={confirmAll === "clear"}
        onConfirm={() => mark.mutateAsync({ status: confirmAll === "clear" ? null : confirmAll, all: true })}
      />
      <Dialog open={exportOpen} onOpenChange={setExportOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Export {selectedCount.toLocaleString()} developer{selectedCount === 1 ? "" : "s"} to a sheet</DialogTitle>
            <DialogDescription>
              {allMatching ? "Every developer matching the filters, not only this page. " : ""}They go to the sheet&apos;s &quot;GitHub Users&quot; tab; emails already there are skipped.
            </DialogDescription>
          </DialogHeader>
          {webhooks.isLoading ? (
            <p className="text-sm text-muted-foreground">Loading your sheets…</p>
          ) : !webhooks.data?.length ? (
            <p className="text-sm">
              You have no sheets yet. <Link className="underline" href="/github/sheets">Add one under GitHub → My Sheets</Link>, then come back.
            </p>
          ) : (
            <div className="flex flex-col gap-4">
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="export_to">Sheet</Label>
                <Select id="export_to" value={exportTo} onChange={(e) => setExportTo(e.target.value)}>
                  {webhooks.data.map((h) => (
                    <option key={h.id} value={h.id}>{h.label}{h.last_error ? " (not working)" : ""}</option>
                  ))}
                </Select>
                {webhooks.data.find((h) => h.id === exportTo)?.last_error && (
                  <p className="text-xs text-destructive">Its last call failed: {webhooks.data.find((h) => h.id === exportTo)?.last_error}</p>
                )}
              </div>
              <p className="text-sm">
                Once they&apos;re in the sheet, your status on them becomes <Badge variant="default">Contacted</Badge>. A status of Replied or Not a fit stays as it is.
              </p>
              <p className="text-xs text-muted-foreground">Emails from a commit are labelled as such in the sheet and are emailed only once someone approves them there (outreach_approved = YES).</p>
            </div>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setExportOpen(false)}>Cancel</Button>
            <Button
              disabled={!webhooks.data?.length || !exportTo || sendExport.isPending}
              loading={sendExport.isPending}
              onClick={() => sendExport.mutate(undefined, { onSuccess: () => setExportOpen(false) })}
            >
              <FileSpreadsheet /> Export
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

/** GitHub → Developers: every developer found by anyone's search, shared so the whole team can use them. Filters,
 * sort and page live in the address, so a filtered list can be bookmarked or shared. */
export default function DevelopersPage() {
  return (
    <Suspense>
      <Developers />
    </Suspense>
  );
}
