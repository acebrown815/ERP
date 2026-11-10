"use client";

import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight } from "lucide-react";
import Link from "next/link";
import { Fragment, useState } from "react";

import { num, PeriodChart, SERIES, Sparkline, StatTile } from "@/components/charts/charts";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Basis, shortLabel } from "@/components/reports/shared";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatAmount } from "@/lib/money";
import type { Brokers } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

export default function BrokersPage() {
  const q = useQuery({ queryKey: ["report-brokers"], queryFn: () => api.get<Brokers>("/reports/brokers") });
  const r = q.data;
  const base = r?.base_currency ?? "";
  const [open, setOpen] = useState<Set<string>>(new Set());
  const toggle = (id: string) => setOpen((s) => {
    const n = new Set(s);
    if (n.has(id)) n.delete(id);
    else n.add(id);
    return n;
  });
  const top = r?.brokers.slice(0, 3) ?? [];

  return (
    <>
      <PageHeader
        title="Brokers"
        description={
          <>
            Customers who introduced others (set <em>Introduced by</em> on a customer): their network, what it paid month by month, and how much of it
            still pays. A network is the broker and everyone beneath them, at any depth.<Basis kind="periods" />
          </>
        }
      />
      {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !r ? <TableSkeleton /> : r.brokers.length === 0 ? (
        <EmptyState title="No brokers yet" description="On a customer, set Introduced by to the customer who brought them to you." />
      ) : (
        <>
          <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile label="Brokers" value={String(r.brokers.length)} hint={`${r.brokers.reduce((n, b) => n + b.introduced, 0)} customers introduced`} />
            <StatTile label="From networks, last 90 days" value={formatAmount(r.brokers.reduce((n, b) => n + num(b.network_last_90), 0).toFixed(2))} unit={base}
              hint={`Of ${formatAmount(r.received_last_90)} received from everyone`} />
            <StatTile label="Biggest network, last 90 days" value={top[0]?.name ?? "—"} hint={top[0] ? `${formatAmount(top[0].network_last_90)} ${base} · ${top[0].share_pct ?? 0}% of income` : undefined} />
            <StatTile label="Introduced customers still paying" value={`${r.brokers.reduce((n, b) => n + b.paying, 0)} of ${r.brokers.reduce((n, b) => n + b.introduced, 0)}`} hint="Paid in the last 90 days" />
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
            <Table>
              <THead>
                <TR>
                  <TH className="w-8" />
                  <TH>Broker</TH>
                  <TH className="text-right" title="Introduced by them, and in total at any depth">Introduced</TH>
                  <TH className="text-right" title="Paid in the last 90 days">Still paying</TH>
                  <TH className="text-right" title="The network, last 90 days, against the 90 before">Last 90 days ({base})</TH>
                  <TH className="text-right" title="Share of everything received in the last 90 days">Share</TH>
                  <TH className="text-right" title="The broker and everyone beneath them, all time">All time ({base})</TH>
                  <TH title={r.periods.map((p) => shortLabel(p.label)).join(", ")}>Trend</TH>
                </TR>
              </THead>
              <TBody>
                {r.brokers.map((b) => {
                  const expanded = open.has(b.party_id);
                  return (
                    <Fragment key={b.party_id}>
                      <TR>
                        <TD>
                          <button type="button" className="rounded p-0.5 text-muted-foreground hover:bg-muted" aria-expanded={expanded}
                            aria-label={`${expanded ? "Hide" : "Show"} the customers ${b.name} introduced`} onClick={() => toggle(b.party_id)}>
                            {expanded ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
                          </button>
                        </TD>
                        <TD>
                          <Link href={`/parties/${b.party_id}`} className="font-medium hover:underline">{b.name}</Link>
                          {!b.is_active && <Badge variant="muted" className="ml-2">Inactive</Badge>}
                          <span className="block text-xs text-muted-foreground">Paid {formatAmount(b.own_total)} {base} themselves</span>
                        </TD>
                        <TD className="tabular text-right">{b.direct}{b.introduced !== b.direct && <span className="text-muted-foreground"> / {b.introduced}</span>}</TD>
                        <TD className={cn("tabular text-right", b.paying < b.introduced && "text-warning")}>{b.paying} of {b.introduced}</TD>
                        <TD className="tabular whitespace-nowrap text-right">
                          {formatAmount(b.network_last_90)}
                          {b.change_pct != null && <span className={cn("ml-1 text-xs", Number(b.change_pct) < 0 ? "text-destructive" : "text-success")}>{Number(b.change_pct) > 0 ? "+" : ""}{b.change_pct}%</span>}
                        </TD>
                        <TD className="tabular text-right">{b.share_pct ? `${b.share_pct}%` : "—"}</TD>
                        <TD className="tabular text-right font-medium">{formatAmount(b.network_total)}</TD>
                        <TD><Sparkline values={b.by_period.map(num)} label={`${b.name}'s network per month`} /></TD>
                      </TR>
                      {expanded && b.customers.map((c) => (
                        <TR key={`${b.party_id}-${c.party_id}`} className="bg-muted/30 text-sm">
                          <TD />
                          <TD>
                            <span style={{ paddingLeft: (c.depth - 1) * 18 }} className="inline-block">
                              <Link href={`/parties/${c.party_id}`} className="hover:underline">{c.name}</Link>
                              <span className="ml-2 text-xs text-muted-foreground">via {c.introduced_by}</span>
                            </span>
                          </TD>
                          <TD />
                          <TD className="text-right">
                            {c.paying ? <Badge variant="success">Paying</Badge> : c.last_payment ? <Badge variant="warning">Quiet</Badge> : <Badge variant="outline">Never paid</Badge>}
                          </TD>
                          <TD className="tabular text-right">{formatAmount(c.last_90)}</TD>
                          <TD className="whitespace-nowrap text-right text-xs text-muted-foreground">{c.first_payment ? `since ${formatDate(c.first_payment)}` : ""}</TD>
                          <TD className="tabular text-right">{formatAmount(c.total)}</TD>
                          <TD className="whitespace-nowrap text-xs text-muted-foreground">{c.last_payment ? `last ${formatDate(c.last_payment)}` : ""}</TD>
                        </TR>
                      ))}
                    </Fragment>
                  );
                })}
              </TBody>
            </Table>
          </Card>
        </>
      )}
    </>
  );
}
