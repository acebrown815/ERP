"use client";

import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";

import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { ALL_TIME_FROM } from "@/lib/report-ranges";
import { buildIntroductionTree, visibleRows } from "@/lib/introductions";
import { formatAmount } from "@/lib/money";
import { useCompany } from "@/lib/queries";
import { useCan } from "@/lib/session";
import type { Page, Party, PartyReport } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Customers under whoever introduced them, with what each one and their whole network has paid. */
export function CustomerTree({ showInactive }: { showInactive: boolean }) {
  const can = useCan();
  const base = useCompany().data?.base_currency ?? "USD";
  const seesMoney = can("reports.financial");
  const parties = useQuery({
    queryKey: ["parties", "customer", "tree"],
    queryFn: () => api.get<Page<Party>>("/parties", { kind: "customer", page_size: 500 }),
  });
  const today = new Date().toISOString().slice(0, 10);
  const paid = useQuery({
    queryKey: ["report-party-payments", "receive", "all-time"],
    queryFn: () => api.get<PartyReport>("/reports/party-payments", { direction: "receive", from: ALL_TIME_FROM, to: today }),
    enabled: seesMoney,
  });
  const received = useMemo(
    () => new Map((paid.data?.rows ?? []).filter((r) => r.party_id).map((r) => [r.party_id!, Number(r.total)])),
    [paid.data],
  );
  const tree = useMemo(() => buildIntroductionTree(parties.data?.items ?? [], received, showInactive), [parties.data, received, showInactive]);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const toggle = (id: string) => setCollapsed((s) => {
    const next = new Set(s);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    return next;
  });
  const brokers = tree.filter((n) => n.children.length > 0);

  if (parties.isError) return <ErrorState error={parties.error} onRetry={() => parties.refetch()} />;
  if (!parties.data) return <TableSkeleton />;
  if (tree.length === 0) return <EmptyState title="No customers yet" />;
  const rows = visibleRows(tree, collapsed);
  return (
    <>
      <div className="flex flex-wrap items-center gap-3 border-b px-3 py-2 text-sm text-muted-foreground">
        <span>
          {brokers.length} {brokers.length === 1 ? "customer has" : "customers have"} introduced others. Set who introduced a customer when you edit them.
          {seesMoney && brokers.length > 0 && <> <Link href="/reports/parties?view=brokers" className="text-primary hover:underline">Brokers report →</Link></>}
        </span>
        {brokers.length > 0 && (
          <span className="ml-auto flex gap-2">
            <Button variant="ghost" size="sm" onClick={() => setCollapsed(new Set())}>Expand all</Button>
            <Button variant="ghost" size="sm" onClick={() => setCollapsed(new Set(brokers.map((n) => n.party.id)))}>Collapse all</Button>
          </span>
        )}
      </div>
      <Table>
        <THead>
          <TR>
            <TH>Name</TH>
            <TH>Number</TH>
            <TH>Contact</TH>
            <TH>Email</TH>
            {seesMoney && <TH className="text-right" title="Received from this customer, all time">Received ({base})</TH>}
            {seesMoney && <TH className="text-right" title="Received from this customer and everyone they introduced, at any depth">With introduced ({base})</TH>}
          </TR>
        </THead>
        <TBody>
          {rows.map((n) => {
            const open = !collapsed.has(n.party.id);
            return (
              <TR key={n.party.id} className={cn(n.depth === 0 && n.children.length > 0 && "bg-muted/30")}>
                <TD>
                  <span className="flex items-center gap-1" style={{ paddingLeft: n.depth * 22 }}>
                    {n.children.length > 0 ? (
                      <button type="button" className="rounded p-0.5 text-muted-foreground hover:bg-muted" aria-expanded={open}
                        aria-label={`${open ? "Hide" : "Show"} customers introduced by ${n.party.name}`} onClick={() => toggle(n.party.id)}>
                        {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
                      </button>
                    ) : <span className="inline-block w-5" aria-hidden />}
                    <Link href={`/parties/${n.party.id}`} className="font-medium hover:underline">{n.party.name}</Link>
                    {n.introducedCount > 0 && <Badge variant="outline" className="ml-1">introduced {n.introducedCount}</Badge>}
                    {!n.party.is_active && <Badge variant="muted" className="ml-1">Inactive</Badge>}
                  </span>
                </TD>
                <TD><span className="font-mono text-xs">{n.party.number}</span></TD>
                <TD>{n.party.contact_name ?? "—"}</TD>
                <TD>{n.party.email ?? "—"}</TD>
                {seesMoney && <TD className="tabular text-right">{n.own ? formatAmount(n.own.toFixed(2)) : "—"}</TD>}
                {seesMoney && (
                  <TD className={cn("tabular text-right", n.children.length > 0 ? "font-medium" : "text-muted-foreground")}>
                    {n.children.length > 0 ? formatAmount(n.network.toFixed(2)) : ""}
                  </TD>
                )}
              </TR>
            );
          })}
        </TBody>
      </Table>
    </>
  );
}
