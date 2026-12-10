"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ChartLine, ClipboardList, Pencil, Receipt, Repeat, Target } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { AccessCard } from "@/components/erp/access-card";
import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { EmployeeSalaryView } from "@/components/salary/employee-salary";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Select } from "@/components/ui/input";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import { useDepartments, useFormulas } from "@/lib/queries";
import { useCan, useMe } from "@/lib/session";
import type { CompAssignment, Employee, EmployeeDetail } from "@/lib/types";
import { formatDate } from "@/lib/utils";

const STATUS_VARIANT = { active: "success", on_leave: "warning", terminated: "muted" } as const;

function ChangeFormula({ employee, onClose }: { employee: Employee; onClose: () => void }) {
  const qc = useQueryClient();
  const formulas = useFormulas();
  const [formulaId, setFormulaId] = useState("");
  const [from, setFrom] = useState(localToday());
  const save = useMutation({
    mutationFn: () => api.post("/comp-assignments", { employee_id: employee.id, formula_id: formulaId, effective_from: from, end_previous: true }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["comp-assignments", employee.id] });
      qc.invalidateQueries({ queryKey: ["employee-salary", employee.id] });
      toast.success("Salary formula updated");
      onClose();
    },
    onError: (err) => toast.error(err instanceof ApiError ? [err.message, ...err.errors.map((e) => e.message)].join(" · ") : "Could not save"),
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Salary formula for {employee.full_name}</DialogTitle>
          <DialogDescription>The current formula, if any, ends the day before the new one starts.</DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-4">
          <FormField id="cf_formula" label="Formula" required>
            <Select id="cf_formula" value={formulaId} onChange={(e) => setFormulaId(e.target.value)}>
              <option value="">Choose…</option>
              {formulas.data?.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </Select>
          </FormField>
          <FormField id="cf_from" label="From" required><Input id="cf_from" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></FormField>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={!formulaId || !from} loading={save.isPending} onClick={() => save.mutate()}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function localToday(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function EditAssignmentDates({ assignment, onClose }: { assignment: CompAssignment; onClose: () => void }) {
  const qc = useQueryClient();
  const [from, setFrom] = useState(assignment.effective_from);
  const [to, setTo] = useState(assignment.effective_to ?? "");
  const save = useMutation({
    mutationFn: () =>
      api.patch(`/comp-assignments/${assignment.id}`, { version: assignment.version, effective_from: from, effective_to: to || null }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["comp-assignments", assignment.employee_id] });
      qc.invalidateQueries({ queryKey: ["employee-salary", assignment.employee_id] });
      toast.success("Dates updated");
      onClose();
    },
    onError: (err) => toast.error(err instanceof ApiError ? [err.message, ...err.errors.map((e) => e.message)].join(" · ") : "Could not save"),
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{assignment.formula_name}: dates</DialogTitle>
          <DialogDescription>When this formula applies. Leave the end empty while it still applies. Dates in closed salary periods can&apos;t change.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField id="ad_from" label="From" required><Input id="ad_from" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></FormField>
          <FormField id="ad_to" label="To"><Input id="ad_to" type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} /></FormField>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={!from || (!!to && to < from)} loading={save.isPending} onClick={() => save.mutate()}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function EmployeePage() {
  const { id } = useParams<{ id: string }>();
  const can = useCan();
  const me = useMe();
  const departments = useDepartments();
  const [changing, setChanging] = useState(false);
  const [editingDates, setEditingDates] = useState<CompAssignment | null>(null);
  const employee = useQuery({ queryKey: ["employee", id], queryFn: () => api.get<EmployeeDetail>(`/employees/${id}`) });
  const manager = useQuery({
    queryKey: ["employee", employee.data?.reports_to_id],
    queryFn: () => api.get<EmployeeDetail>(`/employees/${employee.data?.reports_to_id}`),
    enabled: !!employee.data?.reports_to_id,
    retry: false,
  });
  const assignments = useQuery({
    queryKey: ["comp-assignments", id],
    queryFn: () => api.get<CompAssignment[]>("/comp-assignments", { employee_id: id }),
    enabled: can("comp_formulas.read") && (me.permissions["comp_formulas.read"] === "all" || employee.data?.user_id === me.id || !!employee.data?.managed_by_me),
    retry: false,
  });
  if (employee.isError) return <ErrorState error={employee.error} onRetry={() => employee.refetch()} />;
  const e = employee.data;
  if (!e) return <TableSkeleton />;
  // Pay and revenue are private: your own record, a member of a department you manage, or company-wide access (the
  // API enforces this too). Hired managers have no salary or revenue, so those sections don't apply to them.
  const sees = (permission: string) =>
    !e.is_hired_manager && (me.permissions[permission] === "all" || (permission in me.permissions && (e.user_id === me.id || e.managed_by_me)));
  const dept = departments.data?.find((d) => d.id === e.department_id)?.name;
  // Weekly reports: their own, their reviewer's (Reports to, or their department manager), or company-wide reviewers'.
  const seesReports = !e.is_hired_manager && (e.user_id === me.id || me.permissions["work_reports.review"] === "all" || e.reviewed_by_me);

  return (
    <>
      <PageHeader
        title={e.full_name}
        description={[e.number, e.job_title, dept].filter(Boolean).join(" · ")}
        actions={
          <>
            {(can("reports.financial") || e.managed_by_me) && (
              <Button variant="outline" asChild><Link href={`/employees/${e.id}/analysis`}><ChartLine /> Analysis</Link></Button>
            )}
            {seesReports && (
              <Button variant="outline" asChild><Link href={`/weekly-report/people/${e.id}`}><ClipboardList /> Weekly reports</Link></Button>
            )}
            {(can("payments.create", "all") || can("reports.financial") || e.managed_by_me) && (
              <Button variant="outline" asChild><Link href={`/accounting/payment-entries?employee_id=${e.id}`}><Receipt /> Payments</Link></Button>
            )}
            <Button variant="outline" asChild><Link href="/employees"><ArrowLeft /> Directory</Link></Button>
          </>
        }
      />
      <div className="mb-6 grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Profile</CardTitle></CardHeader>
          <CardContent>
            <dl className="grid grid-cols-[8rem_1fr] gap-y-2 text-sm">
              <dt className="text-muted-foreground">Status</dt>
              <dd><Badge variant={STATUS_VARIANT[e.status as keyof typeof STATUS_VARIANT] ?? "default"}>{e.status.replace("_", " ")}</Badge></dd>
              {e.is_hired_manager && (<><dt className="text-muted-foreground">Type</dt><dd><Badge variant="outline">Hired manager</Badge></dd></>)}
              <dt className="text-muted-foreground">Reports to</dt>
              <dd>{e.reports_to_id ? (manager.data ? <Link href={`/employees/${manager.data.id}`} className="hover:underline">{manager.data.full_name}</Link> : "Their manager") : <span className="text-muted-foreground">Not set (their department manager reviews, else administrators)</span>}</dd>
              <dt className="text-muted-foreground">Email</dt><dd>{e.email ?? "—"}</dd>
              <dt className="text-muted-foreground">Phone</dt><dd>{e.phone ?? "—"}</dd>
              <dt className="text-muted-foreground">Started</dt><dd>{formatDate(e.start_date)}</dd>
              {e.end_date && (<><dt className="text-muted-foreground">Left</dt><dd>{formatDate(e.end_date)}</dd></>)}
              <dt className="text-muted-foreground">Sign-in</dt><dd>{e.user_id ? "Linked" : "No account linked"}</dd>
              {can("bidding.read") && (
                <>
                  <dt className="text-muted-foreground">Bidding tabs</dt>
                  <dd className="flex flex-wrap items-center gap-2">
                    {e.bidding_profile_names.length ? e.bidding_profile_names.join(", ") : <span className="text-muted-foreground">Not set</span>}
                    {(me.permissions["bidding.read"] === "all" || e.user_id === me.id) && (
                      <Link href={e.user_id === me.id ? "/bidding/me" : `/bidding/employee?id=${e.id}`} className="inline-flex items-center gap-1 text-xs text-primary hover:underline">
                        <Target className="size-3" aria-hidden /> Bidding
                      </Link>
                    )}
                  </dd>
                </>
              )}
            </dl>
          </CardContent>
        </Card>
        {sees("comp_formulas.read") && (
          <Card>
            <CardHeader className="flex-row items-center justify-between">
              <CardTitle>Salary formula</CardTitle>
              {can("comp_formulas.manage") && <Button size="sm" variant="outline" onClick={() => setChanging(true)}><Repeat /> Change</Button>}
            </CardHeader>
            <CardContent>
              {!assignments.data ? null : assignments.data.length === 0 ? (
                <p className="text-sm text-muted-foreground">No formula assigned. Revenue credited to {e.full_name} won&apos;t turn into salary until one is.</p>
              ) : (
                <ul className="flex flex-col gap-2 text-sm">
                  {assignments.data.map((a) => (
                    <li key={a.id} className="flex justify-between gap-3">
                      {can("comp_formulas.read", "all") ? (
                        <Link href={`/employees/salary-formulas/${a.formula_id}`} className="font-medium hover:underline">{a.formula_name}</Link>
                      ) : <span className="font-medium">{a.formula_name}</span>}
                      <span className="flex items-center gap-1 text-muted-foreground">
                        {formatDate(a.effective_from)} – {a.effective_to ? formatDate(a.effective_to) : "ongoing"}
                        {can("comp_formulas.manage") && (
                          <Button size="icon" variant="ghost" className="size-7" aria-label="Edit dates" title="Edit dates" onClick={() => setEditingDates(a)}><Pencil /></Button>
                        )}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        )}
      </div>
      {sees("salary.read") && <EmployeeSalaryView employeeId={e.id} path={`/employees/${e.id}/salary`} showRevenue={sees("revenue.read")} />}
      {(can("users.manage") || can("roles.manage") || can("employees.manage")) && <div className="mt-6"><AccessCard employeeId={e.id} /></div>}
      {changing && <ChangeFormula employee={e} onClose={() => setChanging(false)} />}
      {editingDates && <EditAssignmentDates assignment={editingDates} onClose={() => setEditingDates(null)} />}
    </>
  );
}
