"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Download, Search } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";

import { DataTable } from "@/components/erp/data-table";
import { PageHeader } from "@/components/erp/page-header";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { Badge, Card, CardContent } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { useMe } from "@/lib/session";
import type { DevCandidate, DevEmailSources, DevFinder, Page } from "@/lib/types";
import { cn, formatDateTime } from "@/lib/utils";

const PAGE_SIZE = 50;

type EmailSource = "" | "profile" | "commit";
const SOURCES: { value: EmailSource; label: string; hint: string }[] = [
  { value: "", label: "All emails", hint: "Every developer" },
  { value: "profile", label: "Public on profile", hint: "The email is shown publicly on their GitHub profile" },
  { value: "commit", label: "From a commit", hint: "Not public on their profile: taken from one of their public commits" },
];

/** One line of text, cut to its cell's width; the whole text shows on hover. A link when given `href`. */
function Clip({ text, href, className, title, newTab = true }: { text: string; href?: string; className?: string; title?: string; newTab?: boolean }) {
  const cls = cn("block truncate", className);
  return href ? (
    <a className={cn(cls, "hover:underline")} href={href} title={title ?? text} {...(newTab ? { target: "_blank", rel: "noreferrer" } : {})}>{text}</a>
  ) : (
    <span className={cls} title={title ?? text}>{text}</span>
  );
}

/** GitHub → Developers: every developer found by anyone's search, shared so the whole team can use them. */
export default function DevelopersPage() {
  const me = useMe();
  const [q, setQ] = useState("");
  const [foundBy, setFoundBy] = useState("");
  const [emailSource, setEmailSource] = useState<EmailSource>("");
  const [page, setPage] = useState(1);
  const others = { q: q.trim() || undefined, found_by: foundBy || undefined };
  const filters = { ...others, email_source: emailSource || undefined };
  const list = useQuery({
    queryKey: ["dev-search", "candidates", filters, page],
    queryFn: () => api.get<Page<DevCandidate>>("/dev-search/candidates", { ...filters, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
    refetchInterval: 15000,
  });
  // Counts on the email-source buttons, for the other filters as they are.
  const sources = useQuery({
    queryKey: ["dev-search", "email-sources", others],
    queryFn: () => api.get<DevEmailSources>("/dev-search/candidates/email-sources", others),
    placeholderData: keepPreviousData,
    refetchInterval: 15000,
  });
  const finders = useQuery({
    queryKey: ["dev-search", "finders"],
    queryFn: () => api.get<DevFinder[]>("/dev-search/candidates/finders"),
    refetchInterval: 60000,
  });
  const exportQs = new URLSearchParams(Object.entries(filters).filter((e): e is [string, string] => !!e[1]));
  const otherFinders = (finders.data ?? []).filter((f) => f.user_id !== me.id);
  const mine = finders.data?.find((f) => f.user_id === me.id);
  const count = (s: EmailSource) =>
    sources.data ? (s === "" ? sources.data.profile + sources.data.commit : sources.data[s]) : undefined;

  // Five columns sharing the page's width (fitWidth): Developer and Email take what the others leave.
  const columns = useMemo<ColumnDef<DevCandidate, unknown>[]>(
    () => [
      {
        header: "Developer",
        accessorKey: "login",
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
        accessorKey: "email",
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
      { header: "Location", accessorKey: "location", size: 160, cell: ({ getValue }) => <Clip text={(getValue() as string | null) ?? "—"} /> },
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
            <Input className="w-full sm:w-56" placeholder="Search name, email, company…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="Search developers" />
            <Select className="w-full sm:w-52" value={foundBy} onChange={(e) => { setFoundBy(e.target.value); setPage(1); }} aria-label="Found by">
              <option value="">Found by anyone</option>
              <option value={me.id}>Found by me{mine ? ` (${mine.found})` : ""}</option>
              {otherFinders.map((f) => <option key={f.user_id} value={f.user_id}>{f.name} ({f.found})</option>)}
            </Select>
            <Button variant="outline" className="sm:ml-auto" asChild><a href={`/api/v1/dev-search/candidates/export?${exportQs}`} download><Download /> CSV</a></Button>
          </div>
          <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Where the email comes from">
            {SOURCES.map((s) => {
              const on = emailSource === s.value;
              const n = count(s.value);
              return (
                <Button
                  key={s.value || "all"}
                  size="sm"
                  variant={on ? "default" : "outline"}
                  aria-pressed={on}
                  title={s.hint}
                  onClick={() => { setEmailSource(s.value); setPage(1); }}
                >
                  {s.label}
                  {n !== undefined && <span className={cn("tabular", on ? "opacity-80" : "text-muted-foreground")}>{n.toLocaleString()}</span>}
                </Button>
              );
            })}
            {mine && !foundBy && <span className="text-sm text-muted-foreground sm:ml-auto">{mine.found.toLocaleString()} found by you</span>}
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
                {q || foundBy || emailSource ? "No developers match." : <>No developers yet. <Link className="underline" href="/github/searches">Start a search</Link>.</>}
              </p>
            }
            pagination={list.data ? { page, pageSize: PAGE_SIZE, total: list.data.total, onPageChange: setPage } : undefined}
          />
        </CardContent>
      </Card>
    </>
  );
}
