"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Plus, Search } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";

import { DataTable } from "@/components/erp/data-table";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState } from "@/components/erp/states";
import { CustomerTree } from "@/components/parties/customer-tree";
import { KIND_LABEL, PartyDialog, type PartyKind } from "@/components/parties/party-dialog";
import { Button } from "@/components/ui/button";
import { Checkbox, Input } from "@/components/ui/input";
import { Badge, Card } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { useServerSort } from "@/lib/server-sort";
import { useCan } from "@/lib/session";
import { formatAmount } from "@/lib/money";
import type { Page, Party, PartyTotals } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

export function PartyList({ kind }: { kind: PartyKind }) {
  const can = useCan();
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const [showInactive, setShowInactive] = useState(false);
  const [creating, setCreating] = useState(false);
  // Customers are shown under whoever introduced them, unless searching or asked for a plain list.
  const [flat, setFlat] = useState(false);
  const tree = kind === "customer" && !flat && !q.trim();
  const sort = useServerSort(() => setPage(1));
  const parties = useQuery({
    queryKey: ["parties", kind, page, q, showInactive, sort.params],
    queryFn: () => api.get<Page<Party>>("/parties", { kind, page, page_size: 25, q, is_active: showInactive ? undefined : true, ...sort.params }),
    placeholderData: keepPreviousData,
    enabled: !tree,
  });
  // Totals only (one row each): how many are active and inactive, whatever the search or view.
  const count = (active: boolean) => api.get<Page<Party>>("/parties", { kind, page_size: 1, is_active: active }).then((r) => r.total);
  const activeCount = useQuery({ queryKey: ["parties", kind, "count", true], queryFn: () => count(true) });
  const inactiveCount = useQuery({ queryKey: ["parties", kind, "count", false], queryFn: () => count(false) });
  // What was paid to each supplier, or received from each customer, all time. Money, so for whoever reads the
  // financial reports. (The customer tree shows its own totals.)
  const direction = kind === "supplier" ? "pay" : kind === "customer" ? "receive" : null;
  const showPaid = direction !== null && can("reports.financial");
  const totals = useQuery({
    queryKey: ["parties", "totals", direction],
    queryFn: () => api.get<PartyTotals>("/reports/party-totals", { direction: direction! }),
    enabled: showPaid && !tree,
  });
  const columns = useMemo<ColumnDef<Party, unknown>[]>(
    () => [
      {
        accessorKey: "name",
        header: "Name",
        cell: ({ row }) => (
          <Link href={`/parties/${row.original.id}`} className="font-medium hover:underline">
            {row.original.name}
            {!row.original.is_active && <Badge variant="muted" className="ml-2">Inactive</Badge>}
          </Link>
        ),
      },
      { accessorKey: "number", header: "Number", cell: ({ getValue }) => <span className="font-mono text-xs">{getValue() as string}</span> },
      { accessorKey: "contact_name", header: "Contact", cell: ({ row }) => row.original.contact_name ?? "—" },
      { accessorKey: "email", header: "Email", cell: ({ row }) => row.original.email ?? "—" },
      { accessorKey: "default_currency", header: "Currency", cell: ({ row }) => row.original.default_currency ?? "—" },
      ...(showPaid ? [paidColumn(totals.data, direction === "pay" ? "Total paid" : "Total received")] : []),
    ],
    [showPaid, totals.data, direction],
  );
  const label = KIND_LABEL[kind];
  return (
    <>
      <PageHeader
        title={label.many}
        actions={can("parties.manage") && <Button onClick={() => setCreating(true)}><Plus /> New {label.one.toLowerCase()}</Button>}
      />
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b p-3">
          <div className="relative w-full max-w-sm">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted-foreground" aria-hidden />
            <Input aria-label="Search" placeholder="Name, number or email" className="pl-8" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          </div>
          <div className="flex flex-wrap items-center gap-4">
            {activeCount.data !== undefined && inactiveCount.data !== undefined && (
              <span className="text-sm text-muted-foreground" aria-live="polite">
                <span className="font-medium text-foreground">{activeCount.data}</span> active
                {" · "}
                <span className="font-medium text-foreground">{inactiveCount.data}</span> inactive
              </span>
            )}
            {kind === "customer" && (
              <div className="flex gap-1 rounded-md border p-0.5 text-sm" role="radiogroup" aria-label="Arrange">
                {([["tree", "By introducer"], ["flat", "List"]] as const).map(([k, text]) => (
                  <button key={k} type="button" role="radio" aria-checked={(k === "flat") === flat} onClick={() => setFlat(k === "flat")}
                    className={cn("rounded px-3 py-1", (k === "flat") === flat ? "bg-accent font-medium text-accent-foreground" : "text-muted-foreground")}>
                    {text}
                  </button>
                ))}
              </div>
            )}
            <label className="flex items-center gap-2 text-sm text-muted-foreground">
              <Checkbox checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} /> Show inactive
            </label>
          </div>
        </div>
        {tree ? <CustomerTree showInactive={showInactive} /> : <DataTable columns={columns} data={parties.data?.items} isLoading={parties.isLoading} error={parties.error}
          getRowId={(p) => p.id} pagination={parties.data && { page, pageSize: 25, total: parties.data.total, onPageChange: setPage }}
          sort={sort.prop}
          empty={<EmptyState title={`No ${label.many.toLowerCase()} yet`} description="Add them here, or import a CSV under Settings → Data & Backups." />} />}
      </Card>
      {creating && <PartyDialog kind={kind} party={null} onClose={() => setCreating(false)} />}
    </>
  );
}

/** The total paid to each supplier or received from each customer (posted payments, base currency), how many payments
 * and the last one's date. */
function paidColumn(totals: PartyTotals | undefined, title: string): ColumnDef<Party, unknown> {
  const byParty = new Map((totals?.items ?? []).map((t) => [t.party_id, t]));
  return {
    id: "total_paid",
    header: () => <span className="block text-right">{title}{totals ? ` (${totals.base_currency})` : ""}</span>,
    enableSorting: false,
    cell: ({ row }) => {
      const t = byParty.get(row.original.id);
      if (!totals) return null;
      if (!t) return <span className="block text-right text-muted-foreground">—</span>;
      return (
        <div className="text-right">
          <span className="tabular font-medium">{formatAmount(t.total)}</span>
          <span className="block text-xs text-muted-foreground">
            {t.payments} payment{t.payments === 1 ? "" : "s"}{t.last_date ? ` · last ${formatDate(t.last_date)}` : ""}
          </span>
        </div>
      );
    },
  };
}
