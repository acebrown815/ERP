"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ExternalLink, FileSpreadsheet, Pencil, Plus, Search, Upload } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { toast } from "sonner";

import { BidsTable, DataBar } from "@/components/bidding/shared";
import { PeriodChart, SERIES, StatTile } from "@/components/charts/charts";
import { DataTable } from "@/components/erp/data-table";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { BidDialog } from "@/components/platform-bids/bid-dialog";
import { ImportDialog } from "@/components/platform-bids/import-dialog";
import { KIND, type Kind, money, pct, STATUS, type Status, StatusBadge, won } from "@/components/platform-bids/shared";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { useServerSort } from "@/lib/server-sort";
import type { DataState } from "@/lib/bidding";
import type { Page, PlatformBid, PlatformBidGroup, PlatformBidOptions, PlatformBidStats } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

const PERIODS = { "30": "Last 30 days", "90": "Last 90 days", "365": "Last 12 months", all: "All time" } as const;
type Period = keyof typeof PERIODS;

function since(period: Period): string | undefined {
  if (period === "all") return undefined;
  const d = new Date();
  d.setDate(d.getDate() - Number(period));
  return d.toLocaleDateString("en-CA");
}

/** Every bid on every platform: the bids sheet's job-board applications next to Upwork, micro1 and the others. */
function AllBids() {
  const params = useSearchParams();
  const router = useRouter();
  const tab = params.get("tab") === "bids" ? "bids" : "overview";
  const [period, setPeriod] = useState<Period>("90");
  const [platform, setPlatform] = useState("");
  const [person, setPerson] = useState("");
  const [editing, setEditing] = useState<PlatformBid | "new" | null>(null);
  const [importing, setImporting] = useState(false);
  const options = useQuery({ queryKey: ["platform-bids", "options"], queryFn: () => api.get<PlatformBidOptions>("/platform-bids/options") });
  const filters = { date_from: since(period), platform_id: platform || undefined, employee_id: person || undefined };

  if (options.isError) return <ErrorState error={options.error} onRetry={() => options.refetch()} />;
  const o = options.data;
  if (!o) return <TableSkeleton />;
  const canAdd = o.can_write && (!!o.me || o.record_for_others);
  const setTab = (t: "overview" | "bids") => router.replace(t === "bids" ? "/bidding/bids?tab=bids" : "/bidding/bids");
  // Job boards on the list: the bids sheet's own table, with its scores, résumés, duplicates and job-list matches.
  const jobBoardsTable = tab === "bids" && platform === o.job_boards_id && o.sees_job_boards;

  return (
    <>
      <PageHeader
        title="All bids"
        description="Every bid, on every platform: job-board applications from the bids sheet, and proposals and applications on Upwork, AI-training platforms like micro1, and others."
        actions={
          canAdd && (
            <>
              <Button variant="outline" onClick={() => setImporting(true)}><Upload /> Import</Button>
              <Button onClick={() => setEditing("new")}><Plus /> Add bid</Button>
            </>
          )
        }
      />
      <div className="mb-5 flex flex-wrap items-center gap-2">
        <nav aria-label="Views" className="flex w-fit gap-1 rounded-lg border bg-card p-1">
          {(["overview", "bids"] as const).map((t) => (
            <button key={t} type="button" aria-current={tab === t ? "page" : undefined} onClick={() => setTab(t)}
              className={cn("rounded-md px-3 py-1.5 text-sm font-medium", tab === t ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground")}>
              {t === "overview" ? "Overview" : "All bids"}
            </button>
          ))}
        </nav>
        <div className="ml-auto flex flex-wrap gap-2">
          <Select aria-label="Period" className="w-auto" value={period} onChange={(e) => setPeriod(e.target.value as Period)}>
            {(Object.keys(PERIODS) as Period[]).map((p) => <option key={p} value={p}>{PERIODS[p]}</option>)}
          </Select>
          <Select aria-label="Platform" className="w-auto" value={platform} onChange={(e) => setPlatform(e.target.value)}>
            <option value="">All platforms</option>
            {o.platforms.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </Select>
          <Select aria-label="Person" className="w-auto" value={person} onChange={(e) => setPerson(e.target.value)}>
            <option value="">Everyone</option>
            {o.me && <option value={o.me}>Me</option>}
            {o.people.filter((p) => p.id !== o.me).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </Select>
        </div>
      </div>

      {o.sees_job_boards && <SheetFreshness />}
      {tab === "overview" ? (
        <Overview filters={filters} onPlatform={setPlatform} onPerson={setPerson} canAdd={canAdd} onAdd={() => setEditing("new")} />
      ) : jobBoardsTable ? (
        <Card><BidsTable /></Card>
      ) : (
        <Bids filters={filters} onEdit={setEditing} />
      )}

      {editing && <BidDialog bid={editing === "new" ? null : editing} options={o} onClose={() => setEditing(null)} />}
      {importing && <ImportDialog options={o} onClose={() => setImporting(false)} />}
    </>
  );
}

/** When the bids sheet was last read, and any problem reading it. */
function SheetFreshness() {
  const q = useQuery({ queryKey: ["bidding", "bids", "state"], queryFn: async () => (await api.get<{ data: DataState }>("/bidding/bids", { page_size: 1 })).data });
  return <DataBar data={q.data} />;
}

type Filters = { date_from?: string; platform_id?: string; employee_id?: string };
type Week = PlatformBidStats["weeks"][number];

/** The weeks from the first to the last, with the quiet ones as zeros, so the chart doesn't skip over them. */
function everyWeek(weeks: Week[]): Week[] {
  if (weeks.length < 2) return weeks;
  const by = new Map(weeks.map((w) => [w.week_start, w]));
  const out: Week[] = [];
  const d = new Date(`${weeks[0]!.week_start}T00:00:00Z`);
  const end = weeks.at(-1)!.week_start;
  for (let iso = weeks[0]!.week_start; iso <= end; d.setUTCDate(d.getUTCDate() + 7), iso = d.toISOString().slice(0, 10)) {
    out.push(by.get(iso) ?? { week_start: iso, bids: 0, replied: 0, hired: 0 });
  }
  return out;
}

function Overview({ filters, onPlatform, onPerson, canAdd, onAdd }: { filters: Filters; onPlatform: (id: string) => void; onPerson: (id: string) => void; canAdd: boolean; onAdd: () => void }) {
  const q = useQuery({
    queryKey: ["platform-bids", "stats", filters],
    queryFn: () => api.get<PlatformBidStats>("/platform-bids/stats", filters),
    placeholderData: keepPreviousData,
  });
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const s = q.data;
  if (!s) return <TableSkeleton />;
  const t = s.total;
  // Job-board applications have no status (the extension only records that they were sent): rates leave them out.
  const untracked = t.bids - t.tracked;
  if (t.bids === 0) {
    return (
      <EmptyState
        title="No bids in this period"
        description="Add the proposals and applications you send, by hand, from a CSV file, or from a tab of the bids sheet set to a platform, to see how each platform performs."
        action={canAdd ? <Button onClick={onAdd}><Plus /> Add bid</Button> : undefined}
      />
    );
  }
  return (
    <div className="flex flex-col gap-6">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <StatTile label="Bids" value={String(t.bids)} hint={untracked ? `${untracked} job-board applications · ${t.open} open` : `${t.open} still open`} />
        <StatTile label="Response rate" value={pct(t.response_rate)} hint={t.tracked ? `${t.replied} of ${t.tracked} tracked bids replied` : "No tracked bids yet"} />
        <StatTile label="Interviews" value={String(t.interview)} hint={`${pct(t.interview_rate)} of tracked bids`} />
        <StatTile label="Hired" value={String(t.hired)} hint={`${pct(t.hire_rate)} of tracked bids`} tone={t.hired ? "good" : undefined} />
        <StatTile label="Won" value={won(t.won)} hint={t.connects_per_hire ? `${t.connects_per_hire} Connects per hire` : t.connects ? `${t.connects} Connects spent` : "Hired bids' amounts"} />
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Bids per week</CardTitle>
          <CardDescription>How many went out, how many got a reply, and how many were hired.</CardDescription>
        </CardHeader>
        <CardContent>
          <PeriodChart
            label="Bids, replies and hires per week"
            counts
            height={220}
            data={everyWeek(s.weeks).map((w) => ({ label: formatDate(w.week_start), bids: w.bids, replied: w.replied, hired: w.hired }))}
            bars={[{ key: "bids", label: "Bids", color: SERIES[0] }, { key: "replied", label: "Replied", color: SERIES[1] }]}
            line={{ key: "hired", label: "Hired", color: SERIES[2] }}
          />
        </CardContent>
      </Card>

      <div className="grid gap-6">
        <Breakdown
          title="By platform"
          description="Which platforms answer, interview and hire. Click one to filter. Job-board applications have no status, so only their count shows."
          rows={s.platforms}
          onPick={onPlatform}
        />
        <Breakdown title="By person" description="Who bids where, and how it goes. Click someone to filter." rows={s.people} onPick={onPerson} />
      </div>
    </div>
  );
}

function Breakdown({ title, description, rows, onPick }: { title: string; description: string; rows: PlatformBidGroup[]; onPick: (id: string) => void }) {
  const max = Math.max(...rows.map((r) => r.bids), 1);
  const table = useSort(rows, {
    name: (r) => r.name,
    bids: (r) => r.bids,
    replied: (r) => (r.tracked ? r.replied : null),
    interview: (r) => (r.tracked ? r.interview : null),
    hired: (r) => (r.tracked ? r.hired : null),
    response: (r) => r.response_rate,
    // Amounts in different currencies are simply added: close enough to order by.
    won: (r) => Object.values(r.won).reduce((n, v) => n + Math.max(0, Number(v) || 0), 0) || null,
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent className="overflow-x-auto p-0">
        <Table>
          <THead>
            <TR>
              <SortTH sort={table.head("name")}>Name</SortTH><SortTH sort={table.head("bids")}>Bids</SortTH><SortTH sort={table.head("replied")} className="text-right">Replied</SortTH>
              <SortTH sort={table.head("interview")} className="text-right">Interview</SortTH><SortTH sort={table.head("hired")} className="text-right">Hired</SortTH>
              <SortTH sort={table.head("response")} className="text-right" title="Replied or further, of all bids">Response</SortTH><SortTH sort={table.head("won")} className="text-right">Won</SortTH>
            </TR>
          </THead>
          <TBody>
            {table.rows.map((r) => (
              <TR key={r.id} className="cursor-pointer hover:bg-muted/50" onClick={() => onPick(r.id)}>
                <TD className="font-medium">{r.name}</TD>
                <TD>
                  <span className="inline-flex items-center gap-2">
                    <span className="h-1.5 w-16 overflow-hidden rounded-full bg-muted" aria-hidden>
                      <span className="block h-full rounded-full bg-primary" style={{ width: `${(r.bids / max) * 100}%` }} />
                    </span>
                    <span className="tabular">{r.bids}</span>
                  </span>
                </TD>
                <TD className="tabular text-right">{r.tracked ? r.replied : "—"}</TD>
                <TD className="tabular text-right">{r.tracked ? r.interview : "—"}</TD>
                <TD className={cn("tabular text-right", r.hired > 0 && "font-medium text-success")}>{r.tracked ? r.hired : "—"}</TD>
                <TD className="tabular text-right">{pct(r.response_rate)}</TD>
                <TD className="tabular whitespace-nowrap text-right">{won(r.won)}</TD>
              </TR>
            ))}
          </TBody>
        </Table>
      </CardContent>
    </Card>
  );
}

function Bids({ filters, onEdit }: { filters: Filters; onEdit: (b: PlatformBid) => void }) {
  const qc = useQueryClient();
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [kind, setKind] = useState("");
  const sort = useServerSort(() => setPage(1));
  const bids = useQuery({
    queryKey: ["platform-bids", "list", filters, page, q, status, kind, sort.params],
    queryFn: () =>
      api.get<Page<PlatformBid>>("/platform-bids", { ...filters, page, page_size: 50, q: q || undefined, status: status || undefined, kind: kind || undefined, ...sort.params }),
    placeholderData: keepPreviousData,
  });
  const move = useMutation({
    mutationFn: ({ bid, to }: { bid: PlatformBid; to: Status }) => api.patch<PlatformBid>(`/platform-bids/${bid.id}`, { version: bid.version, status: to }),
    onSuccess: (b) => {
      qc.invalidateQueries({ queryKey: ["platform-bids"] });
      toast.success(`Marked ${STATUS[b.status as Status]?.label.toLowerCase()}`);
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not update"),
  });
  const columns = useMemo<ColumnDef<PlatformBid, unknown>[]>(
    () => [
      { accessorKey: "bid_date", header: "Date", cell: ({ row }) => <span className="tabular whitespace-nowrap">{formatDate(row.original.bid_date)}</span> },
      { id: "person", header: "Person", accessorFn: (b) => b.employee_name, cell: ({ row }) => row.original.employee_name },
      {
        id: "platform",
        accessorFn: (b) => b.platform_name,
        header: "Platform",
        cell: ({ row }) => (
          <span className="flex flex-col">
            <span>{row.original.platform_name}</span>
            {row.original.account && <span className="text-xs text-muted-foreground">{row.original.account}</span>}
            {row.original.sheet_tab && (
              <span className="text-xs text-muted-foreground" title="Read from the bids sheet: change it there">
                <FileSpreadsheet className="mr-1 inline size-3" aria-hidden />{row.original.sheet_tab}
              </span>
            )}
          </span>
        ),
      },
      {
        id: "job",
        accessorFn: (b) => b.title,
        header: "Job",
        cell: ({ row }) => (
          <span className="flex max-w-80 flex-col">
            <span className="flex items-center gap-1 font-medium">
              <span className="truncate">{row.original.title}</span>
              {row.original.url && (
                <a href={row.original.url} target="_blank" rel="noopener noreferrer" className="shrink-0 text-muted-foreground hover:text-foreground" aria-label="Open the job" onClick={(e) => e.stopPropagation()}>
                  <ExternalLink className="size-3.5" />
                </a>
              )}
            </span>
            <span className="truncate text-xs text-muted-foreground">
              {(row.original.source === "job_board"
                ? [row.original.client, row.original.location, row.original.resume && `Résumé ${row.original.resume}`, row.original.score !== null && row.original.score !== undefined && `Score ${row.original.score}`]
                : [KIND[row.original.kind as Kind], row.original.client]
              ).filter(Boolean).join(" · ")}
            </span>
            {row.original.duplicate && <span className="text-xs text-warning">Also applied from another tab</span>}
          </span>
        ),
      },
      {
        id: "amount",
        accessorFn: (b) => b.amount,
        header: () => <span className="block text-right">Amount</span>,
        cell: ({ row }) => (
          <span className="tabular block whitespace-nowrap text-right">
            {money(row.original.amount, row.original.currency, row.original.rate_type)}
            {row.original.connects !== null && row.original.connects !== undefined && <span className="block text-xs text-muted-foreground">{row.original.connects} Connects</span>}
          </span>
        ),
      },
      {
        id: "status",
        accessorFn: (b) => b.status,
        header: "Status",
        cell: ({ row }) =>
          row.original.source === "job_board" ? (
            <Badge variant="muted" title="Job-board applications have no status: the extension records that they were sent">Applied</Badge>
          ) : row.original.can_edit ? (
            <Select aria-label={`Status of ${row.original.title}`} className="h-8 w-36 text-xs" value={row.original.status}
              onChange={(e) => move.mutate({ bid: row.original, to: e.target.value as Status })}>
              {(Object.keys(STATUS) as Status[]).map((s) => <option key={s} value={s}>{STATUS[s].label}</option>)}
            </Select>
          ) : (
            <StatusBadge status={row.original.status} />
          ),
      },
      {
        id: "edit",
        header: () => <span className="sr-only">Edit</span>,
        cell: ({ row }) =>
          row.original.can_edit && (
            <Button variant="ghost" size="icon" aria-label={`Edit ${row.original.title}`} onClick={() => onEdit(row.original)}><Pencil /></Button>
          ),
      },
    ],
    [onEdit], // eslint-disable-line react-hooks/exhaustive-deps
  );
  return (
    <Card>
      <div className="flex flex-col gap-2 border-b p-3 sm:flex-row">
        <div className="relative w-full max-w-sm">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted-foreground" aria-hidden />
          <Input aria-label="Search" placeholder="Job, client, account or notes" className="pl-8" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
        </div>
        <Select aria-label="Status" className="sm:w-40" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
          <option value="">All statuses</option>
          {(Object.keys(STATUS) as Status[]).map((s) => <option key={s} value={s}>{STATUS[s].label}</option>)}
        </Select>
        <Select aria-label="Type" className="sm:w-40" value={kind} onChange={(e) => { setKind(e.target.value); setPage(1); }}>
          <option value="">All types</option>
          {(Object.keys(KIND) as Kind[]).map((k) => <option key={k} value={k}>{KIND[k]}</option>)}
        </Select>
      </div>
      <DataTable
        columns={columns}
        data={bids.data?.items}
        isLoading={bids.isLoading}
        error={bids.error}
        getRowId={(b) => b.id}
        pagination={bids.data && { page, pageSize: 50, total: bids.data.total, onPageChange: setPage }}
        sort={sort.prop}
        empty={<EmptyState title="No bids found" description="Try another period, platform, person or status." />}
      />
    </Card>
  );
}

export default function AllBidsPage() {
  return (
    <Suspense fallback={<TableSkeleton />}>
      <AllBids />
    </Suspense>
  );
}
