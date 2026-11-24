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
import type { DevCandidate, DevFinder, Page } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const PAGE_SIZE = 50;

/** GitHub → Developers: every developer found by anyone's search, shared so the whole team can use them. */
export default function DevelopersPage() {
  const me = useMe();
  const [q, setQ] = useState("");
  const [foundBy, setFoundBy] = useState("");
  const [page, setPage] = useState(1);
  const filters = { q: q.trim() || undefined, found_by: foundBy || undefined };
  const list = useQuery({
    queryKey: ["dev-search", "candidates", filters, page],
    queryFn: () => api.get<Page<DevCandidate>>("/dev-search/candidates", { ...filters, page, page_size: PAGE_SIZE }),
    placeholderData: keepPreviousData,
    refetchInterval: 15000,
  });
  const finders = useQuery({
    queryKey: ["dev-search", "finders"],
    queryFn: () => api.get<DevFinder[]>("/dev-search/candidates/finders"),
    refetchInterval: 60000,
  });
  const exportQs = new URLSearchParams(Object.entries(filters).filter((e): e is [string, string] => !!e[1]));
  const others = (finders.data ?? []).filter((f) => f.user_id !== me.id);
  const mine = finders.data?.find((f) => f.user_id === me.id);

  const columns = useMemo<ColumnDef<DevCandidate, unknown>[]>(
    () => [
      {
        header: "Developer",
        accessorKey: "login",
        cell: ({ row: { original: c } }) => (
          <div className="min-w-0">
            <a className="font-medium hover:underline" href={c.profile_url} target="_blank" rel="noreferrer">{c.name ?? c.login}</a>
            <p className="text-xs text-muted-foreground">@{c.login}{c.company && ` · ${c.company}`}</p>
          </div>
        ),
      },
      {
        header: "Email",
        accessorKey: "email",
        cell: ({ row: { original: c } }) => (
          <div className="min-w-0">
            <a className="hover:underline" href={`mailto:${c.email}`}>{c.email}</a>
            {c.email_commit_url && (
              <p className="text-xs text-muted-foreground">
                <a className="hover:underline" href={c.email_commit_url} target="_blank" rel="noreferrer" title="Not on their profile: taken from one of their public commits">from a commit</a>
              </p>
            )}
          </div>
        ),
      },
      { header: "Location", accessorKey: "location", cell: ({ getValue }) => (getValue() as string | null) ?? "—" },
      { header: "Repos", accessorKey: "public_repos", meta: { align: "right" } },
      { header: "Followers", accessorKey: "followers", meta: { align: "right" } },
      {
        header: "Website",
        accessorKey: "blog",
        cell: ({ row: { original: c } }) =>
          c.blog ? <a className="hover:underline" href={/^https?:\/\//.test(c.blog) ? c.blog : `https://${c.blog}`} target="_blank" rel="noreferrer">{c.blog.replace(/^https?:\/\//, "")}</a> : "—",
      },
      { header: "Hireable", accessorKey: "hireable", cell: ({ getValue }) => (getValue() ? <Badge variant="success">Yes</Badge> : "") },
      {
        header: "Found by",
        id: "found_by",
        cell: ({ row: { original: c } }) => (
          <div className="min-w-0">
            <p>{c.found_by_name ?? "—"}</p>
            <p className="text-xs text-muted-foreground" title={formatDateTime(c.created_at)}>{c.found_location} · {c.found_keyword}</p>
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
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b p-4">
          <p className="text-sm text-muted-foreground">
            {list.data ? `${list.data.total.toLocaleString()} developers` : "Loading…"}
            {mine && !foundBy && ` · ${mine.found.toLocaleString()} found by you`}
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <Input className="w-56" placeholder="Search name, email, company…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="Search developers" />
            <Select className="w-48" value={foundBy} onChange={(e) => { setFoundBy(e.target.value); setPage(1); }} aria-label="Found by">
              <option value="">Found by anyone</option>
              <option value={me.id}>Found by me{mine ? ` (${mine.found})` : ""}</option>
              {others.map((f) => <option key={f.user_id} value={f.user_id}>{f.name} ({f.found})</option>)}
            </Select>
            <Button variant="outline" asChild><a href={`/api/v1/dev-search/candidates/export?${exportQs}`} download><Download /> CSV</a></Button>
          </div>
        </div>
        <CardContent className="p-0">
          <DataTable
            columns={columns}
            data={list.data?.items}
            isLoading={list.isLoading}
            error={list.error}
            onRetry={() => list.refetch()}
            getRowId={(c) => c.id}
            empty={
              <p className="py-8 text-center text-sm text-muted-foreground">
                {q || foundBy ? "No developers match." : <>No developers yet. <Link className="underline" href="/github/searches">Start a search</Link>.</>}
              </p>
            }
            pagination={list.data ? { page, pageSize: PAGE_SIZE, total: list.data.total, onPageChange: setPage } : undefined}
          />
        </CardContent>
      </Card>
    </>
  );
}
