"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Download, Search, SlidersHorizontal, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState, type InputHTMLAttributes } from "react";

import { DataTable } from "@/components/erp/data-table";
import { PageHeader } from "@/components/erp/page-header";
import { Button } from "@/components/ui/button";
import { Checkbox, Input, Select } from "@/components/ui/input";
import { Badge, Card, CardContent, Label } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { useMe } from "@/lib/session";
import type { DevCandidate, DevEmailSources, DevFacets, DevFinder, Page } from "@/lib/types";
import { cn, formatDateTime } from "@/lib/utils";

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
const FILTER_KEYS = ["q", "keyword", "location", "found_by", "email_source", "lives_in", "min_followers", "min_repos", "hireable", "has_website", "added_from", "added_to"] as const;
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
  const me = useMe();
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
  const facets = useQuery({ queryKey: ["dev-search", "facets"], queryFn: () => api.get<DevFacets>("/dev-search/candidates/facets"), refetchInterval: 60000 });
  const finders = useQuery({ queryKey: ["dev-search", "finders"], queryFn: () => api.get<DevFinder[]>("/dev-search/candidates/finders"), refetchInterval: 60000 });
  const exportQs = new URLSearchParams({ ...(query as Record<string, string>), sort });
  const otherFinders = (finders.data ?? []).filter((f) => f.user_id !== me.id);
  const mine = finders.data?.find((f) => f.user_id === me.id);
  const count = (s: EmailSource) => (sources.data ? (s === "" ? sources.data.profile + sources.data.commit : sources.data[s]) : undefined);
  const anyFilter = Object.keys(query).length > 0;

  // Five columns sharing the page's width (fitWidth): Developer and Email take what the others leave.
  const columns = useMemo<ColumnDef<DevCandidate, unknown>[]>(
    () => [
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
      { header: "Location", id: "location", size: 160, cell: ({ row: { original: c } }) => <Clip text={c.location ?? "—"} /> },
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
    [],
  );

  return (
    <>
      <PageHeader
        title="GitHub Developers"
        description="Every developer found by anyone's GitHub search, shared with the whole team. Each one is saved once, with an email from their profile or a public commit."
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
            <Select className="w-full sm:w-52" value={filters.found_by} onChange={(e) => set({ found_by: e.target.value })} aria-label="Found by">
              <option value="">Found by anyone</option>
              <option value={me.id}>Found by me{mine ? ` (${mine.found.toLocaleString()})` : ""}</option>
              {otherFinders.map((f) => <option key={f.user_id} value={f.user_id}>{f.name} ({f.found.toLocaleString()})</option>)}
            </Select>
            <Button variant={moreOpen || moreActive ? "secondary" : "outline"} aria-expanded={moreOpen} onClick={() => setMoreOpen((o) => !o)}>
              <SlidersHorizontal /> More filters{moreActive > 0 && <Badge className="ml-1">{moreActive}</Badge>}
            </Button>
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

          <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Where the email comes from">
            {SOURCES.map((s) => {
              const on = filters.email_source === s.value;
              const n = count(s.value);
              return (
                <Button key={s.value || "all"} size="sm" variant={on ? "default" : "outline"} aria-pressed={on} title={s.hint} onClick={() => set({ email_source: s.value })}>
                  {s.label}
                  {n !== undefined && <span className={cn("tabular", on ? "opacity-80" : "text-muted-foreground")}>{n.toLocaleString()}</span>}
                </Button>
              );
            })}
            <span className="flex flex-wrap items-center gap-3 text-sm text-muted-foreground sm:ml-auto">
              <span className="tabular">{list.data ? `${list.data.total.toLocaleString()} ${anyFilter ? "match" : "developers"}` : "Loading…"}</span>
              <Select className="h-8 w-auto" value={String(pageSize)} onChange={(e) => set({ page_size: e.target.value === String(PAGE_SIZES[0]) ? "" : e.target.value })} aria-label="Rows per page">
                {PAGE_SIZES.map((n) => <option key={n} value={n}>{n} per page</option>)}
              </Select>
              {anyFilter && <Button size="sm" variant="ghost" onClick={clearAll}><X /> Clear filters</Button>}
            </span>
          </div>
        </div>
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
            pagination={list.data ? { page, pageSize, total: list.data.total, onPageChange: (p) => set({ page: p > 1 ? String(p) : "" }) } : undefined}
          />
        </CardContent>
      </Card>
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
