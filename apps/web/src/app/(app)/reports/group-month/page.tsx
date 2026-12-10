"use client";

import { useQuery } from "@tanstack/react-query";
import { Printer } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatAmount, sign, subtract } from "@/lib/money";
import { useCan } from "@/lib/session";
import type { GroupBriefManager, GroupMonthReport } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

type Figures = GroupMonthReport["current"];

export default function GroupMonthPage() {
  return (
    <Suspense>
      <GroupMonth />
    </Suspense>
  );
}

/** One group's salary period on one page (reporting/group_month.py): the manager's own group, or, for finance and
 * administrators, any manager's. Made to be printed or sent; managers are told when a period closes. */
function GroupMonth() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const finance = useCan()("reports.financial");
  const managers = useQuery({
    queryKey: ["report-brief-groups"],
    queryFn: () => api.get<GroupBriefManager[]>("/reports/brief/groups"),
    enabled: finance,
  });
  const managerId = params.get("manager_id") ?? (finance ? managers.data?.[0]?.manager_id ?? "" : "");
  const periodId = params.get("period_id") ?? "";
  const q = useQuery({
    queryKey: ["report-group-month", managerId, periodId],
    queryFn: () => api.get<GroupMonthReport>("/reports/group-month", { manager_id: managerId || undefined, period_id: periodId || undefined }),
    enabled: !finance || !!managerId,
  });
  const go = (next: Record<string, string>) => {
    const p = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(next)) {
      if (v) p.set(k, v);
      else p.delete(k);
    }
    router.replace(`${pathname}?${p.toString()}`, { scroll: false });
  };
  const m = q.data;

  return (
    <>
      <PageHeader
        title={m ? `${finance ? `${m.manager_name}'s group` : "Your group"}: ${m.current.label}` : "Group Month"}
        description="One salary period of a group: the manager and everyone in the departments they manage. Revenue, expenses, salary and what is left for the company, against the period before and the group's target. Ready to print or send."
        actions={
          <div className="flex flex-wrap items-center gap-2 print:hidden">
            {finance && !!managers.data?.length && (
              <Select aria-label="Group" value={managerId} onChange={(e) => go({ manager_id: e.target.value })} className="w-64">
                {managers.data.map((g) => (
                  <option key={g.manager_id} value={g.manager_id}>
                    {g.name}{g.departments.length ? ` (${g.departments.join(", ")})` : ""}
                  </option>
                ))}
              </Select>
            )}
            {m && (
              <Select aria-label="Salary period" value={m.period_id} onChange={(e) => go({ period_id: e.target.value })} className="w-44">
                {m.periods.map((p) => <option key={p.id} value={p.id}>{p.label}{p.closed ? "" : " (open)"}</option>)}
              </Select>
            )}
            <Button variant="outline" onClick={() => window.print()} disabled={!m}><Printer /> Print</Button>
          </div>
        }
      />
      {finance && managers.data && managers.data.length === 0 ? (
        <EmptyState title="No department managers" description="Give a department a manager under Employees → Departments." />
      ) : q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !m ? <TableSkeleton /> : <Report m={m} />}
    </>
  );
}

function Report({ m }: { m: GroupMonthReport }) {
  const base = m.base_currency;
  const prev = m.previous;
  return (
    <div className="flex flex-col gap-6">
      <p className="text-sm text-muted-foreground">
        {m.departments.join(", ")} · {formatDate(m.period_start)} – {formatDate(m.period_end)} ·{" "}
        {m.closed ? <Badge variant="muted">Closed: final figures</Badge> : <Badge variant="warning">Open: {Math.round(Number(m.elapsed) * 100)}% of the period gone</Badge>}
      </p>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Figure label="Revenue" now={m.current.revenue} before={prev?.revenue} base={base} target={m.target_revenue} elapsed={m.closed ? null : m.elapsed} />
        <Figure label="Expenses" now={m.current.expenses} before={prev?.expenses} base={base} lowerIsBetter />
        <Figure label="Salary" now={m.current.salary} before={prev?.salary} base={base} lowerIsBetter />
        <Figure label="Left for the company" now={m.current.contribution} before={prev?.contribution} base={base} target={m.target_contribution} elapsed={m.closed ? null : m.elapsed} />
      </div>
      <Card>
        <CardHeader>
          <CardTitle>People</CardTitle>
          <CardDescription>
            This period, and net revenue and salary in {prev?.label ?? "the period before"}. Salary includes a manager&apos;s department share.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Table>
            <THead>
              <TR>
                <TH>Name</TH>
                <TH>Department</TH>
                <TH className="text-right">Revenue</TH>
                <TH className="text-right">Expenses</TH>
                <TH className="text-right">Net</TH>
                <TH className="text-right">Salary</TH>
                <TH className="text-right">Net before</TH>
                <TH className="text-right">Salary before</TH>
              </TR>
            </THead>
            <TBody>
              {m.members.map((x) => (
                <TR key={x.employee_id}>
                  <TD>
                    <Link href={`/employees/${x.employee_id}`} className="font-medium hover:underline">{x.name}</Link>
                    {x.is_manager && <span className="ml-1 text-xs text-muted-foreground">(manager)</span>}
                  </TD>
                  <TD className="text-muted-foreground">{x.department ?? "—"}</TD>
                  <TD className="tabular text-right">{formatAmount(x.revenue)}</TD>
                  <TD className="tabular text-right">{formatAmount(x.expenses)}</TD>
                  <TD className="tabular text-right font-medium">{formatAmount(x.net)}</TD>
                  <TD className="tabular text-right">{formatAmount(x.salary)}</TD>
                  <TD className="tabular text-right text-muted-foreground">{x.previous_net == null ? "—" : formatAmount(x.previous_net)}</TD>
                  <TD className="tabular text-right text-muted-foreground">{x.previous_salary == null ? "—" : formatAmount(x.previous_salary)}</TD>
                </TR>
              ))}
              <TR className="font-semibold">
                <TD colSpan={2}>Group</TD>
                <Totals f={m.current} />
                <TD className="tabular text-right text-muted-foreground">{prev ? formatAmount(prev.net) : "—"}</TD>
                <TD className="tabular text-right text-muted-foreground">{prev ? formatAmount(prev.salary) : "—"}</TD>
              </TR>
            </TBody>
          </Table>
          <p className="mt-3 text-xs text-muted-foreground">Amounts in {base}. The group is today&apos;s members of the departments.</p>
        </CardContent>
      </Card>
    </div>
  );
}

function Totals({ f }: { f: Figures }) {
  return (
    <>
      <TD className="tabular text-right">{formatAmount(f.revenue)}</TD>
      <TD className="tabular text-right">{formatAmount(f.expenses)}</TD>
      <TD className="tabular text-right">{formatAmount(f.net)}</TD>
      <TD className="tabular text-right">{formatAmount(f.salary)}</TD>
    </>
  );
}

function Figure({ label, now, before, base, target, elapsed, lowerIsBetter }: {
  label: string;
  now: string;
  before?: string;
  base: string;
  target?: string | null;
  elapsed?: string | null;
  lowerIsBetter?: boolean;
}) {
  const diff = before != null ? subtract(now, before) : null;
  const better = diff != null && sign(diff) !== 0 && (sign(diff) > 0) !== !!lowerIsBetter;
  const share = target && Number(target) > 0 ? Number(now) / Number(target) : null;
  const pace = share != null && elapsed ? share / Number(elapsed) : null;
  return (
    <Card>
      <CardContent className="py-4">
        <p className="text-sm text-muted-foreground">{label}</p>
        <p className="tabular mt-1 text-2xl font-semibold">{formatAmount(now)} <span className="text-sm font-normal text-muted-foreground">{base}</span></p>
        {diff != null && (
          <p className={cn("text-xs", sign(diff) === 0 ? "text-muted-foreground" : better ? "text-success" : "text-destructive")}>
            {sign(diff) > 0 ? "+" : ""}{formatAmount(diff)} on the period before
          </p>
        )}
        {share != null && (
          <p className={cn("mt-0.5 text-xs", share >= 1 || (pace ?? 0) >= 1 ? "text-success" : (pace ?? share) >= 0.8 ? "text-warning" : "text-destructive")}>
            Target {formatAmount(target)}: {Math.round(share * 100)}%
            {elapsed ? ` with ${Math.round(Number(elapsed) * 100)}% of the period gone` : share >= 1 ? ", reached" : ", missed"}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
