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
import type { Department, Formula } from "@/lib/types";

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
  const [form, setForm] = useState({
    name: dept?.name ?? "",
    parent_id: dept?.parent_id ?? "",
    manager_employee_id: dept?.manager_employee_id ?? "",
    share_formula_id: dept?.share_formula_id ?? "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const set = <K extends keyof typeof form>(k: K, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const blocked = dept ? selfAndBelow(all, dept.id) : new Set<string>();

  const save = useMutation({
    mutationFn: () => {
      const body = {
        name: form.name.trim(),
        parent_id: form.parent_id || null,
        manager_employee_id: form.manager_employee_id || null,
        share_formula_id: form.share_formula_id || null,
      };
      return dept ? api.patch<Department>(`/departments/${dept.id}`, body) : api.post<Department>("/departments", body);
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
          <FormField id="d_formula" label="Department share formula" error={errors.share_formula_id}
            hint="Paid to the manager on top of their own formula. Empty: no department share.">
            <Select id="d_formula" value={form.share_formula_id} onChange={(e) => set("share_formula_id", e.target.value)}>
              <option value="">None</option>
              {formulas.data?.filter((f) => f.is_active || f.id === form.share_formula_id).map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </Select>
          </FormField>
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
