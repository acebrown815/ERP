"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronDown, ChevronRight, Search } from "lucide-react";
import Link from "next/link";
import { Fragment, useMemo, useState } from "react";

import { num, PeriodChart, SERIES, Sparkline, StatTile } from "@/components/charts/charts";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Basis, shortLabel } from "@/components/reports/shared";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatAmount } from "@/lib/money";
import type { Brokers } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

type Broker = Brokers["brokers"][number];
type SortKey = "name" | "paying" | "last_90" | "total";

const SORTS: Record<SortKey, (b: Broker) => number | string> = {
  name: (b) => b.name.toLowerCase(),
  paying: (b) => (b.introduced ? b.paying / b.introduced : 0),
  last_90: (b) => num(b.network_last_90),
  total: (b) => num(b.network_total),
};

/** A share as a thin bar with the percentage beside it. */
function ShareBar({ pct, label }: { pct: number | null; label: string }) {
  if (pct === null) return <span className="block text-right text-muted-foreground">—</span>;
  return (
    <div className="flex items-center justify-end gap-2" title={label}>
      <div className="h-1.5 w-16 overflow-hidden rounded-full bg-muted">
        <div className="h-full rounded-full bg-primary" style={{ width: `${Math.min(100, Math.max(0, pct))}%` }} />
      </div>
      <span className="tabular w-11 text-right text-xs text-muted-foreground">{pct.toFixed(1)}%</span>
    </div>
  );
}

function SortHead({ label, k, sort, desc, onSort, className, title }: {
  label: string; k: SortKey; sort: SortKey; desc: boolean; onSort: (k: SortKey) => void; className?: string; title?: string;
}) {
  const active = sort === k;
  const Icon = !active ? ArrowUpDown : desc ? ArrowDown : ArrowUp;
  return (
    <TH className={className} title={title} aria-sort={active ? (desc ? "descending" : "ascending") : undefined}>
      <button type="button" onClick={() => onSort(k)} className={cn("inline-flex items-center gap-1 uppercase hover:text-foreground", active && "text-foreground")}>
        {label}
        <Icon className={cn("size-3", !active && "opacity-40")} />
      </button>
    </TH>
  );
}

/** Customers who introduced others: their network, what it paid month by month, and how much of it still pays. */
export function BrokersView() {
  const q = useQuery({ queryKey: ["report-brokers"], queryFn: () => api.get<Brokers>("/reports/brokers") });
  const r = q.data;
  const base = r?.base_currency ?? "";
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [sort, setSort] = useState<SortKey>("last_90");
  const [desc, setDesc] = useState(true);
  const [search, setSearch] = useState("");

  const toggle = (id: string) => setOpen((s) => {
    const n = new Set(s);
    if (n.has(id)) n.delete(id);
    else n.add(id);
    return n;
  });
  const onSort = (k: SortKey) => {
    if (k === sort) setDesc(!desc);
    else {
      setSort(k);
      setDesc(k !== "name"); // names A→Z, figures biggest first
    }
  };

  const needle = search.trim().toLowerCase();
  const rows = useMemo(() => {
    const all = r?.brokers ?? [];
    // A broker matches by their own name or any customer in their network.
    const kept = needle ? all.filter((b) => b.name.toLowerCase().includes(needle) || b.customers.some((c) => c.name.toLowerCase().includes(needle))) : all;
    const key = SORTS[sort];
    return [...kept].sort((a, b) => {
      const x = key(a), y = key(b);
      const c = x < y ? -1 : x > y ? 1 : 0;
      return desc ? -c : c;
    });
  }, [r, needle, sort, desc]);

  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!r) return <TableSkeleton />;
  if (r.brokers.length === 0) {
    return <EmptyState title="No brokers yet" description="On a customer, set Introduced by to the customer who brought them to you." />;
  }

  // The three biggest networks over the last 90 days, whatever the table is sorted by.
  const top = [...r.brokers].sort((a, b) => num(b.network_last_90) - num(a.network_last_90)).slice(0, 3);
  const introduced = r.brokers.reduce((n, b) => n + b.introduced, 0);
  const paying = r.brokers.reduce((n, b) => n + b.paying, 0);
  const allOpen = rows.length > 0 && rows.every((b) => open.has(b.party_id));

  return (
    <>
      <p className="mb-4 text-sm text-muted-foreground">
        Customers who introduced others (set <em>Introduced by</em> on a customer): their network, what it paid month by month, and how much of it still
        pays. A network is the broker and everyone beneath them, at any depth.<Basis kind="periods" />
      </p>

      <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile label="Brokers" value={String(r.brokers.length)} hint={`${introduced} customers introduced`} />
        <StatTile label="From networks, last 90 days" value={formatAmount(r.brokers.reduce((n, b) => n + num(b.network_last_90), 0).toFixed(2))} unit={base}
          hint={`Of ${formatAmount(r.received_last_90)} received from everyone`} />
        <StatTile label="Biggest network, last 90 days" value={top[0]?.name ?? "—"} hint={top[0] ? `${formatAmount(top[0].network_last_90)} ${base} · ${top[0].share_pct ?? 0}% of income` : undefined} />
        <StatTile label="Introduced customers still paying" value={`${paying} of ${introduced}`} hint="Paid in the last 90 days" />
      </div>

      <Card className="mb-6">
        <CardHeader><CardTitle>Network income per month</CardTitle><CardDescription>The three biggest networks over the last 90 days.</CardDescription></CardHeader>
        <CardContent>
          <PeriodChart
            label="Income from each broker's network per month"
            data={r.periods.map((p, i) => Object.fromEntries([["label", shortLabel(p.label)], ...top.map((b, k) => [`b${k}`, num(b.by_period[i])])]))}
            unit={base}
            bars={top.map((b, k) => ({ key: `b${k}`, label: b.name, color: SERIES[k]! }))}
          />
        </CardContent>
      </Card>

      <Card className="overflow-x-auto">
        <div className="flex flex-wrap items-center gap-2 border-b px-3 py-2">
          <div className="relative w-full max-w-xs">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Find a broker or customer" aria-label="Find a broker or customer" className="h-8 pl-8" />
          </div>
          <span className="text-sm text-muted-foreground">{rows.length === r.brokers.length ? `${rows.length} brokers` : `${rows.length} of ${r.brokers.length} brokers`}</span>
          <Button variant="ghost" size="sm" className="ml-auto" disabled={rows.length === 0}
            onClick={() => setOpen(allOpen ? new Set() : new Set(rows.map((b) => b.party_id)))}>
            {allOpen ? "Collapse all" : "Expand all"}
          </Button>
        </div>
        {rows.length === 0 ? (
          <EmptyState title="No broker or customer matches" description={`Nothing called “${search.trim()}”.`} />
        ) : (
          <Table>
            <THead>
              <TR>
                <TH className="w-8" />
                <SortHead label="Broker" k="name" sort={sort} desc={desc} onSort={onSort} />
                <SortHead label="Still paying" k="paying" sort={sort} desc={desc} onSort={onSort} className="text-right" title="Introduced customers who paid in the last 90 days" />
                <SortHead label={`Last 90 days (${base})`} k="last_90" sort={sort} desc={desc} onSort={onSort} className="text-right" title="The whole network, last 90 days, against the 90 before" />
                <TH className="text-right" title="Share of everything received in the last 90 days; for a customer, their share of the broker's network">Share</TH>
                <SortHead label={`All time (${base})`} k="total" sort={sort} desc={desc} onSort={onSort} className="text-right" title="The broker and everyone beneath them, all time" />
                <TH title={r.periods.map((p) => shortLabel(p.label)).join(", ")}>Trend</TH>
              </TR>
            </THead>
            <TBody>
              {rows.map((b) => {
                const expanded = open.has(b.party_id);
                const network90 = num(b.network_last_90);
                const payingPct = b.introduced ? (b.paying / b.introduced) * 100 : 0;
                return (
                  <Fragment key={b.party_id}>
                    <TR className={cn("cursor-pointer", expanded && "bg-muted/40")} onClick={() => toggle(b.party_id)}>
                      <TD>
                        <button type="button" className="rounded p-0.5 text-muted-foreground hover:bg-muted" aria-expanded={expanded}
                          aria-label={`${expanded ? "Hide" : "Show"} the customers ${b.name} introduced`}
                          onClick={(e) => { e.stopPropagation(); toggle(b.party_id); }}>
                          {expanded ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
                        </button>
                      </TD>
                      <TD>
                        <Link href={`/parties/${b.party_id}`} onClick={(e) => e.stopPropagation()} className="font-medium hover:underline">{b.name}</Link>
                        {!b.is_active && <Badge variant="muted" className="ml-2">Inactive</Badge>}
                        <span className="block text-xs text-muted-foreground">
                          Introduced {b.direct}{b.introduced !== b.direct && `, ${b.introduced} in the whole network`} · paid {formatAmount(b.own_total)} {base} themselves
                        </span>
                      </TD>
                      <TD className="text-right">
                        <span className={cn("tabular", b.paying < b.introduced && "text-warning")}>{b.paying} of {b.introduced}</span>
                        <div className="ml-auto mt-1 h-1 w-16 overflow-hidden rounded-full bg-muted" aria-hidden>
                          <div className={cn("h-full rounded-full", payingPct >= 75 ? "bg-success" : payingPct >= 40 ? "bg-warning" : "bg-destructive")} style={{ width: `${payingPct}%` }} />
                        </div>
                      </TD>
                      <TD className="tabular whitespace-nowrap text-right">
                        <span className="font-medium">{formatAmount(b.network_last_90)}</span>
                        {b.change_pct != null && (
                          <span className={cn("block text-xs", Number(b.change_pct) < 0 ? "text-destructive" : "text-success")}>
                            {Number(b.change_pct) > 0 ? "+" : ""}{b.change_pct}% vs the 90 before
                          </span>
                        )}
                      </TD>
                      <TD><ShareBar pct={b.share_pct == null ? null : Number(b.share_pct)} label="Share of everything received in the last 90 days" /></TD>
                      <TD className="tabular text-right font-medium">{formatAmount(b.network_total)}</TD>
                      <TD><Sparkline values={b.by_period.map(num)} label={`${b.name}'s network per month`} /></TD>
                    </TR>
                    {expanded && (
                      <TR className="bg-muted/40 text-xs uppercase text-muted-foreground hover:bg-muted/40">
                        <TD />
                        <TD className="py-1.5">Introduced customer</TD>
                        <TD className="py-1.5 text-right">Status</TD>
                        <TD className="py-1.5 text-right">Last 90 days</TD>
                        <TD className="py-1.5 text-right">Of the network</TD>
                        <TD className="py-1.5 text-right">All time</TD>
                        <TD className="py-1.5">Paid</TD>
                      </TR>
                    )}
                    {expanded && b.customers.map((c) => {
                      const match = needle && c.name.toLowerCase().includes(needle);
                      return (
                        <TR key={`${b.party_id}-${c.party_id}`} className={cn("bg-muted/20 text-sm", match && "bg-primary/5")}>
                          <TD />
                          <TD>
                            <span style={{ paddingLeft: (c.depth - 1) * 18 }} className="inline-flex items-baseline gap-2">
                              {c.depth > 1 && <span className="text-muted-foreground" aria-hidden>↳</span>}
                              <Link href={`/parties/${c.party_id}`} className="hover:underline">{c.name}</Link>
                              {!c.is_active && <Badge variant="muted">Inactive</Badge>}
                              {c.depth > 1 && <span className="text-xs text-muted-foreground">via {c.introduced_by}</span>}
                            </span>
                          </TD>
                          <TD className="text-right">
                            {c.paying ? <Badge variant="success">Paying</Badge> : c.last_payment ? <Badge variant="warning">Quiet</Badge> : <Badge variant="outline">Never paid</Badge>}
                          </TD>
                          <TD className="tabular text-right">{formatAmount(c.last_90)}</TD>
                          <TD><ShareBar pct={network90 > 0 ? (num(c.last_90) / network90) * 100 : null} label={`Share of ${b.name}'s network, last 90 days`} /></TD>
                          <TD className="tabular text-right">{formatAmount(c.total)}</TD>
                          <TD className="whitespace-nowrap text-xs text-muted-foreground">
                            {c.first_payment ? `${formatDate(c.first_payment)} – ${formatDate(c.last_payment)}` : "—"}
                          </TD>
                        </TR>
                      );
                    })}
                  </Fragment>
                );
              })}
            </TBody>
          </Table>
        )}
      </Card>
    </>
  );
}
