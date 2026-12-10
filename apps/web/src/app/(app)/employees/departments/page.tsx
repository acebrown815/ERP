"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Select } from "@/components/ui/input";
import { Card, CardContent } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { useDepartments, useEmployees } from "@/lib/queries";
import { useCan } from "@/lib/session";
import type { Department, Formula, ManagerTerm } from "@/lib/types";
import { formatAmount } from "@/lib/money";
import { formatDate } from "@/lib/utils";

/** Departments in tree order: each one followed by its sub-departments, with its depth. */
function treeOrder(depts: Department[]): { dept: Department; depth: number }[] {
  const ids = new Set(depts.map((d) => d.id));
  const children = new Map<string | null, Department[]>();
  for (const d of depts) {
    const parent = d.parent_id && ids.has(d.parent_id) ? d.parent_id : null;
    children.set(parent, [...(children.get(parent) ?? []), d]);
  }
  const out: { dept: Department; depth: number }[] = [];
  const walk = (parent: string | null, depth: number) => {
    for (const d of (children.get(parent) ?? []).sort((a, b) => a.name.localeCompare(b.name))) {
      out.push({ dept: d, depth });
      walk(d.id, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}

/** The department and everything below it: a department can't move inside these. */
function selfAndBelow(depts: Department[], id: string): Set<string> {
  const out = new Set([id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const d of depts) {
      if (d.parent_id && out.has(d.parent_id) && !out.has(d.id)) {
        out.add(d.id);
        grew = true;
      }
    }
  }
  return out;
}

function DepartmentDialog({ dept, all, onClose }: { dept: Department | null; all: Department[]; onClose: () => void }) {
  const qc = useQueryClient();
  const staff = useEmployees();
  const formulas = useQuery({ queryKey: ["comp-formulas", false], queryFn: () => api.get<Formula[]>("/comp-formulas") });
  const history = useQuery({
    queryKey: ["departments", dept?.id, "managers"],
    queryFn: () => api.get<ManagerTerm[]>(`/departments/${dept!.id}/managers`),
    enabled: !!dept,
  });
  const [form, setForm] = useState({
    name: dept?.name ?? "",
    parent_id: dept?.parent_id ?? "",
    manager_employee_id: dept?.manager_employee_id ?? "",
    share_formula_id: dept?.share_formula_id ?? "",
    manager_from: "",
    target_revenue: dept?.target_revenue ?? "",
    target_contribution: dept?.target_contribution ?? "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const set = <K extends keyof typeof form>(k: K, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const blocked = dept ? selfAndBelow(all, dept.id) : new Set<string>();
  const managerChanged = !!form.manager_employee_id && form.manager_employee_id !== (dept?.manager_employee_id ?? "");
  const targetChanged =
    form.target_revenue !== (dept?.target_revenue ?? "") || form.target_contribution !== (dept?.target_contribution ?? "");

  const save = useMutation({
    mutationFn: async () => {
      const body = {
        name: form.name.trim(),
        parent_id: form.parent_id || null,
        manager_employee_id: form.manager_employee_id || null,
        share_formula_id: form.share_formula_id || null,
        ...(managerChanged && form.manager_from ? { manager_from: form.manager_from } : {}),
      };
      const saved = dept ? await api.patch<Department>(`/departments/${dept.id}`, body) : await api.post<Department>("/departments", body);
      if (targetChanged) {
        await api.put<Department>(`/departments/${saved.id}/target`, {
          revenue: form.target_revenue || null,
          contribution: form.target_contribution || null,
        });
      }
      return saved;
    },
    onSuccess: (d) => {
      qc.invalidateQueries({ queryKey: ["departments"] });
      toast.success(dept ? "Saved" : `${d.name} added`);
      onClose();
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setErrors(err.fieldErrors());
        if (!err.errors.length) toast.error(err.message);
      }
    },
  });

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{dept ? `Edit ${dept.name}` : "New department"}</DialogTitle>
          <DialogDescription>
            The manager sees and manages everyone in this department and its sub-departments. Their salary adds the share formula, applied to those people&apos;s net revenue.
          </DialogDescription>
        </DialogHeader>
        <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          <FormField id="d_name" label="Name" required error={errors.name}>
            <Input id="d_name" value={form.name} onChange={(e) => set("name", e.target.value)} />
          </FormField>
          <FormField id="d_parent" label="Inside" error={errors.parent_id} hint="Empty: a top-level department.">
            <Select id="d_parent" value={form.parent_id} onChange={(e) => set("parent_id", e.target.value)}>
              <option value="">—</option>
              {treeOrder(all).filter(({ dept: d }) => !blocked.has(d.id)).map(({ dept: d, depth }) => (
                <option key={d.id} value={d.id}>{"  ".repeat(depth)}{d.name}</option>
              ))}
            </Select>
          </FormField>
          <FormField id="d_manager" label="Manager" error={errors.manager_employee_id} hint="Staff only: not hires, contractors or freelancers.">
            <Select id="d_manager" value={form.manager_employee_id} onChange={(e) => set("manager_employee_id", e.target.value)}>
              <option value="">No manager</option>
              {staff.data
                ?.filter((s) => !s.is_hired_manager && (s.status !== "terminated" || s.id === form.manager_employee_id))
                .map((s) => <option key={s.id} value={s.id}>{s.full_name}</option>)}
            </Select>
          </FormField>
          {managerChanged && (
            <FormField id="d_manager_from" label="Takes over on" error={errors.manager_from}
              hint={dept?.manager_employee_id
                ? "Today if empty. The department share of this salary period is split by this date: the manager before keeps what they earned until the day before."
                : "The start of this salary period if empty: the share is earned on the group's revenue from this date."}>
              <Input id="d_manager_from" type="date" value={form.manager_from} onChange={(e) => set("manager_from", e.target.value)} />
            </FormField>
          )}
          {dept && !!history.data?.length && (
            <div className="text-xs text-muted-foreground">
              <p className="font-medium text-foreground">Managers so far</p>
              <ul className="mt-1 flex flex-col gap-0.5">
                {history.data.map((t) => (
                  <li key={`${t.manager_employee_id}-${t.start_date}`}>
                    {t.manager_name}: {formatDate(t.start_date)} – {t.end_date ? formatDate(t.end_date) : "now"}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <FormField id="d_formula" label="Department share formula" error={errors.share_formula_id}
            hint="Paid to the manager on top of their own formula. Empty: no department share.">
            <Select id="d_formula" value={form.share_formula_id} onChange={(e) => set("share_formula_id", e.target.value)}>
              <option value="">None</option>
              {formulas.data?.filter((f) => f.is_active || f.id === form.share_formula_id).map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </Select>
          </FormField>
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField id="d_target_revenue" label="Revenue target per salary period" error={errors.target_revenue}
              hint="For the group under this department, from this salary period on. Empty: none.">
              <Input id="d_target_revenue" type="number" min="0" step="any" inputMode="decimal" value={form.target_revenue}
                onChange={(e) => set("target_revenue", e.target.value)} />
            </FormField>
            <FormField id="d_target_contribution" label="Contribution target" error={errors.target_contribution}
              hint="Net revenue less salary. The Watchlist flags a group behind either target.">
              <Input id="d_target_contribution" type="number" step="any" inputMode="decimal" value={form.target_contribution}
                onChange={(e) => set("target_contribution", e.target.value)} />
            </FormField>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" loading={save.isPending} disabled={!form.name.trim()}>{dept ? "Save" : "Add department"}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export default function DepartmentsPage() {
  const can = useCan();
  const qc = useQueryClient();
  const departments = useDepartments();
  const [editing, setEditing] = useState<Department | "new" | null>(null);
  const [deleting, setDeleting] = useState<Department | null>(null);
  const rows = useMemo(() => treeOrder(departments.data ?? []), [departments.data]);
  const manage = can("employees.manage");
  const showFormula = rows.some(({ dept }) => dept.share_formula_id) || manage;

  const remove = useMutation({
    mutationFn: (d: Department) => api.delete(`/departments/${d.id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["departments"] });
      toast.success("Deleted");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not delete"),
  });

  if (departments.isError) return <ErrorState error={departments.error} onRetry={() => departments.refetch()} />;
  return (
    <>
      <PageHeader
        title="Departments"
        description="A department's manager sees their members' records, revenue, salary and projects, reviews their weekly reports and approves their leave. Sub-departments count as members too."
        actions={manage ? <Button onClick={() => setEditing("new")}><Plus /> New department</Button> : undefined}
      />
      <Card>
        <CardContent className="pt-6">
          {!departments.data ? <TableSkeleton /> : rows.length === 0 ? (
            <EmptyState title="No departments yet" description="Add one, then place employees in it from their record." />
          ) : (
            <Table>
              <THead>
                <TR>
                  <TH>Department</TH>
                  <TH>Manager</TH>
                  {showFormula && <TH>Department share</TH>}
                  {showFormula && <TH title="Per salary period, for the group under the department">Target</TH>}
                  <TH className="text-right" title="Placed directly in it / including sub-departments">Members</TH>
                  {manage && <TH className="w-px" />}
                </TR>
              </THead>
              <TBody>
                {rows.map(({ dept: d, depth }) => (
                  <TR key={d.id}>
                    <TD>
                      <span style={{ paddingLeft: `${depth * 1.25}rem` }} className="font-medium">
                        {depth > 0 && <span className="text-muted-foreground" aria-hidden>└ </span>}
                        {d.name}
                      </span>
                    </TD>
                    <TD>
                      {d.manager_employee_id ? (
                        <Link href={`/employees/${d.manager_employee_id}`} className="hover:underline">{d.manager_name}</Link>
                      ) : <span className="text-muted-foreground">—</span>}
                    </TD>
                    {showFormula && (
                      <TD>{d.share_formula_name ?? <span className="text-muted-foreground">{manage ? "None" : "—"}</span>}</TD>
                    )}
                    {showFormula && (
                      <TD className="text-sm">
                        {d.target_revenue == null && d.target_contribution == null ? <span className="text-muted-foreground">—</span> : (
                          <>
                            {d.target_revenue != null && <span className="block">Revenue {formatAmount(d.target_revenue)}</span>}
                            {d.target_contribution != null && <span className="block text-muted-foreground">Contribution {formatAmount(d.target_contribution)}</span>}
                          </>
                        )}
                      </TD>
                    )}
                    <TD className="tabular text-right">
                      {d.members}
                      {d.members_total !== d.members && <span className="text-muted-foreground"> / {d.members_total}</span>}
                    </TD>
                    {manage && (
                      <TD className="whitespace-nowrap">
                        <Button variant="ghost" size="icon" aria-label={`Edit ${d.name}`} onClick={() => setEditing(d)}><Pencil /></Button>
                        <Button variant="ghost" size="icon" aria-label={`Delete ${d.name}`} onClick={() => setDeleting(d)}><Trash2 /></Button>
                      </TD>
                    )}
                  </TR>
                ))}
              </TBody>
            </Table>
          )}
        </CardContent>
      </Card>
      {editing && (
        <DepartmentDialog dept={editing === "new" ? null : editing} all={departments.data ?? []} onClose={() => setEditing(null)} />
      )}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Delete ${deleting?.name ?? "department"}?`}
        description="Only an empty department can be deleted: move its members and sub-departments first."
        confirmLabel="Delete"
        destructive
        onConfirm={() => (deleting ? remove.mutateAsync(deleting).finally(() => setDeleting(null)) : undefined)}
      />
    </>
  );
}
