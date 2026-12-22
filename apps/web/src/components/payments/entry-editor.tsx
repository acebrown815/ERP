"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDownLeft, ArrowLeftRight, ArrowUpRight, Save, Send, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { CategorySelect, useCategories, type CategoryValue } from "@/components/erp/category-select";
import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { FormField } from "@/components/erp/form-field";
import { AccountPicker, PartyChoicePicker, PartyPicker, PaymentAccountPicker, ProjectPicker, EmployeePicker, TaskPicker, useTaskChoices } from "@/components/erp/pickers";
import { AllocationEditor, newSplitRow, type SplitDraft, type SplitMode } from "@/components/payments/allocation-editor";
import { fieldLabel, PostingPreview } from "@/components/payments/posting-preview";
import { Button } from "@/components/ui/button";
import { Input, Select, Textarea } from "@/components/ui/input";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/misc";
import { api, ApiError, newIdempotencyKey } from "@/lib/api";
import { decimals, formatAmount, isDecimal, sign, subtract } from "@/lib/money";
import { currencyPrecision, useCompany, useCurrencies, useEmployees, usePaymentAccounts, useProjects } from "@/lib/queries";
import { useCan } from "@/lib/session";
import type { Employee, EmployeeSalary, PaymentEntry, PaymentPreview, SplitRow } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

type Direction = "receive" | "pay" | "internal_transfer";

type FormState = {
  posting_date: string;
  direction: Direction;
  party_id: string | null;
  method: CategoryValue;
  purpose: CategoryValue;
  category: CategoryValue;
  paid_from_payment_account_id: string | null;
  paid_to_payment_account_id: string | null;
  counter_account_id: string | null;
  amount: string;
  exchange_rate: string;
  received_amount: string;
  received_exchange_rate: string;
  fee_amount: string;
  fee_paid_by: "client" | "company";
  project_id: string | null;
  task_id: string | null;
  employee_id: string | null;
  salary_period_id: string | null;
  reference_no: string;
  description: string;
};

/** Pre-fill for "Pay" on the salary board: employee, amount owed and the period it pays. */
export type SalaryPrefill = { employeeId: string; amount?: string; periodId?: string };

const today = () => new Date().toISOString().slice(0, 10);
const emptyCat = (): CategoryValue => ({ category_id: null, other_text: "" });

function fromEntry(e: PaymentEntry): FormState {
  return {
    posting_date: e.posting_date,
    direction: e.direction as Direction,
    party_id: e.party_id ?? null,
    method: { category_id: e.method_category_id ?? null, other_text: e.method_other_text ?? "" },
    purpose: { category_id: e.purpose_category_id ?? null, other_text: e.purpose_other_text ?? "" },
    category: { category_id: e.category_id ?? null, other_text: e.category_other_text ?? "" },
    paid_from_payment_account_id: e.paid_from_payment_account_id ?? null,
    paid_to_payment_account_id: e.paid_to_payment_account_id ?? null,
    counter_account_id: e.counter_account_id ?? null,
    amount: trimZeros(e.amount),
    exchange_rate: e.exchange_rate ? trimZeros(e.exchange_rate) : "",
    received_amount: e.received_amount ? trimZeros(e.received_amount) : "",
    received_exchange_rate: e.received_exchange_rate ? trimZeros(e.received_exchange_rate) : "",
    fee_amount: Number(e.fee_amount) ? trimZeros(e.fee_amount) : "",
    fee_paid_by: e.fee_paid_by as "client" | "company",
    project_id: e.project_id ?? null,
    task_id: e.task_id ?? null,
    employee_id: e.employee_id ?? null,
    salary_period_id: e.salary_period_id ?? null,
    reference_no: e.reference_no ?? "",
    description: e.description ?? "",
  };
}

type RateLookup = { rate: string; rate_date: string | null };

function rateHint(typed: string, saved: RateLookup | undefined, missing: boolean): string {
  if (typed) return saved ? `Typed; overrides the saved rate ${trimZeros(saved.rate)}` : "Typed on this payment";
  if (saved) return `Empty: uses the saved rate ${trimZeros(saved.rate)}${saved.rate_date ? ` from ${formatDate(saved.rate_date)}` : ""}`;
  return missing ? "No saved rate for this date: enter one, or add it under Currencies & Rates" : "Uses the saved rate for the date";
}

function trimZeros(v: string): string {
  return v.includes(".") ? v.replace(/0+$/, "").replace(/\.$/, "") : v;
}

const blank = (direction: Direction): FormState => ({
  posting_date: today(),
  direction,
  party_id: null,
  method: emptyCat(),
  purpose: emptyCat(),
  category: emptyCat(),
  paid_from_payment_account_id: null,
  paid_to_payment_account_id: null,
  counter_account_id: null,
  amount: "",
  exchange_rate: "",
  received_amount: "",
  received_exchange_rate: "",
  fee_amount: "",
  fee_paid_by: "company",
  project_id: null,
  task_id: null,
  employee_id: null,
  salary_period_id: null,
  reference_no: "",
  description: "",
});

function toBody(f: FormState, splits: SplitRow[] | null) {
  const transfer = f.direction === "internal_transfer";
  return {
    posting_date: f.posting_date,
    direction: f.direction,
    party_id: transfer ? null : f.party_id,
    method_category_id: f.method.category_id,
    method_other_text: f.method.other_text || null,
    purpose_category_id: f.purpose.category_id,
    purpose_other_text: f.purpose.other_text || null,
    category_id: transfer ? null : f.category.category_id,
    category_other_text: transfer ? null : f.category.other_text || null,
    paid_from_payment_account_id: f.direction === "receive" ? null : f.paid_from_payment_account_id,
    paid_to_payment_account_id: f.direction === "pay" ? null : f.paid_to_payment_account_id,
    counter_account_id: transfer ? null : f.counter_account_id,
    amount: f.amount,
    // Empty = the server uses the saved rate for the posting date.
    exchange_rate: f.exchange_rate || null,
    received_amount: transfer && f.received_amount ? f.received_amount : null,
    received_exchange_rate: transfer && f.received_exchange_rate ? f.received_exchange_rate : null,
    fee_amount: f.fee_amount || "0",
    fee_paid_by: f.fee_paid_by,
    project_id: transfer ? null : f.project_id,
    task_id: transfer || !f.project_id ? null : f.task_id,
    employee_id: f.direction === "pay" ? f.employee_id : null,
    salary_period_id: f.direction === "pay" ? f.salary_period_id : null,
    reference_no: f.reference_no || null,
    description: f.description || null,
    allocations: splits,
  };
}

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

const DIRECTIONS: { value: Direction; label: string; icon: typeof ArrowDownLeft; hint: string }[] = [
  { value: "receive", label: "Receive", icon: ArrowDownLeft, hint: "Money came in" },
  { value: "pay", label: "Pay", icon: ArrowUpRight, hint: "Money went out" },
  { value: "internal_transfer", label: "Transfer", icon: ArrowLeftRight, hint: "Between our accounts" },
];

export function PaymentEntryEditor({ entry, salary }: { entry?: PaymentEntry; salary?: SalaryPrefill }) {
  const router = useRouter();
  const qc = useQueryClient();
  const can = useCan();
  const company = useCompany();
  const currencies = useCurrencies();
  const paymentAccounts = usePaymentAccounts();
  const purposes = useCategories("payment_purpose");
  const base = company.data?.base_currency ?? "USD";

  const [form, setForm] = useState<FormState>(() => (entry ? fromEntry(entry) : blank("receive")));
  const [mode, setMode] = useState<SplitMode>(() => (entry?.allocations[0]?.method === "amount" ? "amount" : "percent"));
  const [splits, setSplits] = useState<SplitDraft[]>(() =>
    (entry?.allocations ?? []).map((a) =>
      newSplitRow(a.employee_id, trimZeros((a.method === "amount" ? a.amount : a.percent) ?? "")),
    ),
  );
  const [splitTouched, setSplitTouched] = useState(!!entry?.allocations.length);
  const [confirmSubmit, setConfirmSubmit] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  // Another project: its task (one of the old project's) no longer applies.
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((f) => ({ ...f, [key]: value, ...(key === "project_id" && value !== f.project_id ? { task_id: null } : {}) }));
  // An employee recording their own payment: a receipt credited to them, or an expense tagged to them. The API
  // applies the same rules whatever is sent (apps/api/app/modules/payments/own.py); this only keeps the form simple.
  const ownOnly = can("payments.create") && !can("payments.create", "department");
  // A department manager recording their group's payments: the finance form, for the people in their group (the
  // API checks everyone the payment is about: apps/api/app/modules/payments/group.py). No ledger accounts or transfers.
  const groupOnly = can("payments.create", "department") && !can("payments.create", "all");

  const employees = useEmployees();
  const [prefilled, setPrefilled] = useState(false);
  useEffect(() => {
    if (!salary || prefilled || entry || !purposes.data || !employees.data) return;
    const salaryPurpose = purposes.data.find((c) => c.system_key === "employee_salary");
    const employee = employees.data.find((e) => e.id === salary.employeeId);
    setForm((f) => ({
      ...f,
      direction: "pay",
      purpose: { category_id: salaryPurpose?.id ?? null, other_text: "" },
      party_id: employee?.party_id ?? null,
      amount: salary.amount ?? "",
      salary_period_id: salary.periodId ?? null,
      description: employee ? `Salary, ${employee.full_name}` : "",
    }));
    setPrefilled(true);
  }, [salary, prefilled, entry, purposes.data, employees.data]);

  const ours = paymentAccounts.data?.find(
    (p) => p.id === (form.direction === "receive" ? form.paid_to_payment_account_id : form.paid_from_payment_account_id),
  );
  const dst = paymentAccounts.data?.find((p) => p.id === form.paid_to_payment_account_id);
  const currency = ours?.currency ?? base;
  const precision = currencyPrecision(currencies.data, currency);
  const purpose = purposes.data?.find((c) => c.id === form.purpose.category_id);
  const requiresSplit = !!purpose?.config?.requires_attribution;
  // An expense can be tagged to one employee or split between several: either way it lowers their salary.
  const splitPicked = splits.some((s) => s.employee_id);
  const isHirePayment = purpose?.system_key === "hire_payment";
  const expenseSplit = form.direction === "pay" && purpose?.system_key !== "employee_salary" && !isHirePayment && !form.employee_id;
  const projects = useProjects();
  const selectedProject = projects.data?.find((p) => p.id === form.project_id);
  const taskChoices = useTaskChoices(form.project_id);
  const hirePurpose = purposes.data?.find((c) => c.system_key === "hire_payment");
  // Employees pay the hire only on projects they manage; the API names the hire as payee.
  const myRecord = useQuery({
    queryKey: ["employee", "me"],
    queryFn: () => api.get<Employee>("/employees/me"),
    enabled: ownOnly,
    retry: false,
  });
  // A hire's payment follows from its project: paid to the project's hire, charged to its manager.
  useEffect(() => {
    if (!isHirePayment || !projects.data || !employees.data) return;
    const party = employees.data.find((e) => e.id === selectedProject?.hire_employee_id)?.party_id ?? null;
    setForm((f) =>
      f.party_id === party && !f.employee_id && !f.category.category_id && !f.counter_account_id
        ? f
        : { ...f, party_id: party, employee_id: null, category: { category_id: null, other_text: "" }, counter_account_id: null },
    );
  }, [isHirePayment, selectedProject?.hire_employee_id, projects.data, employees.data]);
  const isTransfer = form.direction === "internal_transfer";
  const crossCurrency = isTransfer && dst && ours && dst.currency !== ours.currency;

  // Exchange rates: a typed rate wins; an empty field means the saved rate for the date is used on submit.
  // The lookups only show which saved rate that would be.
  const rateLookup = useQuery({
    queryKey: ["rate", currency, base, form.posting_date],
    queryFn: () => api.get<RateLookup>("/exchange-rates/lookup", { from: currency, to: base, on: form.posting_date }),
    enabled: currency !== base && !!form.posting_date,
    retry: false,
  });
  const dstRateLookup = useQuery({
    queryKey: ["rate", dst?.currency, base, form.posting_date],
    queryFn: () => api.get<RateLookup>("/exchange-rates/lookup", { from: dst!.currency, to: base, on: form.posting_date }),
    enabled: !!crossCurrency && dst?.currency !== base,
    retry: false,
  });

  // Pre-fill the split from the project's default when the user hasn't edited it.
  const loadProjectDefault = async (projectId: string | null) => {
    if (!projectId) return;
    const rows = await api.get<SplitRow[]>("/payment-entries/proposal", { project_id: projectId });
    setMode("percent");
    setSplits(rows.map((r) => newSplitRow(r.employee_id, trimZeros(String(r.percent ?? "")))));
  };
  useEffect(() => {
    if (!ownOnly && !splitTouched && requiresSplit && form.project_id) void loadProjectDefault(form.project_id);
  }, [form.project_id, requiresSplit, splitTouched, ownOnly]);

  const splitRows: SplitRow[] | null = ownOnly
    ? null // the API credits or tags the payment to them
    : requiresSplit || expenseSplit
    ? splits
        .filter((s) => s.employee_id && isDecimal(s.value) && Number(s.value) > 0)
        .map((s) => ({
          employee_id: s.employee_id!,
          percent: mode === "percent" ? s.value : null,
          amount: mode === "amount" ? s.value : null,
          project_id: form.project_id,
        }))
    : form.direction === "pay"
      ? [] // tagged to one employee, or a salary payment: drop any split saved earlier
      : null;

  const amountError =
    form.amount && (!isDecimal(form.amount) || Number(form.amount) <= 0)
      ? "Enter a positive number"
      : form.amount && decimals(form.amount) > precision
        ? `${currency} allows ${precision} decimal places`
        : undefined;
  const body = useMemo(() => toBody(form, splitRows), [form, JSON.stringify(splitRows)]); // eslint-disable-line react-hooks/exhaustive-deps
  const debounced = useDebounced(body, 400);
  const previewable = !!debounced.amount && isDecimal(debounced.amount) && Number(debounced.amount) > 0 && !amountError;
  const preview = useQuery({
    queryKey: ["payment-preview", debounced],
    queryFn: () => api.post<PaymentPreview>("/payment-entries/preview", debounced),
    enabled: previewable,
    placeholderData: (prev) => prev,
    retry: false,
  });
  const errors = useMemo(() => {
    const out: Record<string, string> = { ...serverErrors };
    for (const e of preview.data?.errors ?? []) if (e.field && !out[String(e.field)]) out[String(e.field)] = String(e.message);
    return out;
  }, [preview.data, serverErrors]);

  const save = useMutation({
    mutationFn: async (): Promise<PaymentEntry> => {
      setServerErrors({});
      if (entry) return api.patch<PaymentEntry>(`/payment-entries/${entry.id}`, { ...body, version: entry.version });
      return api.post<PaymentEntry>("/payment-entries", body, { idempotencyKey: newIdempotencyKey() });
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setServerErrors(err.fieldErrors());
        toast.error(err.status === 412 ? "Someone else changed this payment. Reload to see the latest." : err.message);
      }
    },
  });

  const onSave = async () => {
    const saved = await save.mutateAsync();
    qc.invalidateQueries({ queryKey: ["payment-entries"] });
    toast.success(`Draft ${saved.number} saved`);
    if (!entry) router.replace(`/accounting/payment-entries/${saved.id}`);
    else qc.setQueryData(["payment-entry", saved.id], saved);
  };

  const onSubmit = async () => {
    try {
      const saved = await save.mutateAsync();
      const done = await api.post<PaymentEntry>(`/payment-entries/${saved.id}/submit`, undefined, {
        idempotencyKey: newIdempotencyKey(),
      });
      qc.invalidateQueries({ queryKey: ["payment-entries"] });
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.setQueryData(["payment-entry", done.id], done);
      toast.success(`${done.number} submitted and posted to the ledger`);
      router.replace(`/accounting/payment-entries/${done.id}`);
    } catch (err) {
      if (err instanceof ApiError) {
        setServerErrors(err.fieldErrors());
        toast.error(err.message);
      }
      throw err;
    }
  };

  const setDirection = (d: Direction) =>
    setForm((f) => ({ ...blank(d), posting_date: f.posting_date, amount: f.amount, description: f.description }));

  const canSubmit = can("payments.submit");
  // Employees don't choose the ledger account, so a missing one is solved by choosing a category.
  const categoryError = errors.category_id ?? errors.category_other_text ?? (ownOnly ? errors.counter_account_id : undefined);
  const ready = preview.data?.ok && !preview.isFetching;

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
      <form
        className="flex flex-col gap-6"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void onSave();
        }}
      >
        <Card>
          <CardHeader>
            <CardTitle>Payment</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-5">
            <div role="radiogroup" aria-label="Direction" className={cn("grid gap-2", ownOnly || groupOnly ? "grid-cols-2" : "grid-cols-3")}>
              {DIRECTIONS.filter((d) => !(ownOnly || groupOnly) || d.value !== "internal_transfer").map((d) => (
                <button
                  key={d.value}
                  type="button"
                  role="radio"
                  aria-checked={form.direction === d.value}
                  onClick={() => setDirection(d.value)}
                  className={cn(
                    "flex flex-col items-center gap-1 rounded-md border px-2 py-3 text-sm transition-colors hover:bg-muted",
                    form.direction === d.value && "border-primary bg-accent text-accent-foreground",
                  )}
                >
                  <d.icon className="size-5" aria-hidden />
                  <span className="font-medium">{d.label}</span>
                  <span className="hidden text-xs text-muted-foreground sm:block">{d.hint}</span>
                </button>
              ))}
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <FormField id="posting_date" label="Date" required error={errors.posting_date}>
                <Input id="posting_date" type="date" value={form.posting_date} onChange={(e) => set("posting_date", e.target.value)} />
              </FormField>
              <CategorySelect
                group="payment_purpose"
                label="Purpose"
                required
                value={form.purpose}
                onChange={(v) => set("purpose", v)}
                filter={(c) =>
                  ownOnly
                    ? form.direction === "receive"
                      ? !!c.config?.requires_attribution
                      : c.config?.posting_rule === "P1" || c.config?.posting_rule === "P4"
                    : !c.config?.direction || c.config.direction === form.direction
                }
                error={errors.purpose_category_id ?? errors.purpose_other_text}
              />
            </div>

            {isHirePayment && (
              <div className="grid gap-4 sm:grid-cols-2">
                <FormField id="project" label="Project" required className="sm:col-span-2" error={errors.project_id}
                  hint={projects.data && !projects.data.some((p) => p.hire_employee_id) ? "No project has a hire yet. Select one on the project first." : undefined}>
                  <ProjectPicker id="project" onlyWithHire managedBy={ownOnly ? myRecord.data?.id : undefined} value={form.project_id} onChange={(v) => set("project_id", v)} invalid={!!errors.project_id} />
                </FormField>
                <FormField id="party" label="Paid to" error={errors.party_id} hint="The project's hire.">
                  <Input id="party" readOnly value={selectedProject?.hire_name ?? ""} placeholder="Choose a project first" />
                </FormField>
                <FormField id="charged_to" label="Charged to" hint="Comes off this person's revenue before their salary is calculated.">
                  <Input id="charged_to" readOnly value={selectedProject?.manager_name ?? ""} placeholder="Choose a project first" />
                </FormField>
                {ownOnly && (
                  <p className="text-sm text-muted-foreground sm:col-span-2" role="note">
                    Paid to the hire on a project you manage, and charged to you: it comes off your revenue for the salary period.
                  </p>
                )}
              </div>
            )}

            {!isTransfer && !isHirePayment && (
              <FormField
                id="party"
                label={form.direction === "receive" ? "Received from" : "Paid to"}
                error={errors.party_id}
                hint={purpose?.system_key === "employee_salary" ? "Salary payments go to an employee." : undefined}
              >
                {ownOnly || (groupOnly && purpose?.system_key !== "employee_salary") ? (
                  <PartyChoicePicker
                    id="party"
                    direction={form.direction === "receive" ? "receive" : "pay"}
                    value={form.party_id}
                    onChange={(v) => set("party_id", v)}
                    selectedLabel={entry?.party_id === form.party_id ? entry?.party_name : undefined}
                    invalid={!!errors.party_id}
                  />
                ) : purpose?.system_key === "employee_salary" ? (
                  <EmployeePartyPicker value={form.party_id} onChange={(v) => setForm((f) => ({ ...f, party_id: v, salary_period_id: null }))} />
                ) : (
                  <PartyPicker
                    id="party"
                    value={form.party_id}
                    onChange={(v) => set("party_id", v)}
                    kinds={form.direction === "receive" ? ["customer", "other"] : ["supplier", "other"]}
                    invalid={!!errors.party_id}
                  />
                )}
              </FormField>
            )}

            {form.direction === "pay" && purpose?.system_key === "employee_salary" && form.party_id && (
              <SalaryTarget
                employeeId={employees.data?.find((e) => e.party_id === form.party_id)?.id}
                value={form.salary_period_id}
                onChange={(v) => set("salary_period_id", v)}
                onUseAmount={(v) => set("amount", v)}
                error={errors.salary_period_id}
              />
            )}

            <div className="grid gap-4 sm:grid-cols-2">
              {form.direction !== "receive" && (
                <FormField id="paid_from" label={isTransfer ? "From account" : "Paid from"} required error={errors.paid_from_payment_account_id}>
                  <PaymentAccountPicker
                    id="paid_from"
                    value={form.paid_from_payment_account_id}
                    onChange={(v) => set("paid_from_payment_account_id", v)}
                    invalid={!!errors.paid_from_payment_account_id}
                  />
                </FormField>
              )}
              {form.direction !== "pay" && (
                <FormField id="paid_to" label={isTransfer ? "To account" : "Received into"} required error={errors.paid_to_payment_account_id}>
                  <PaymentAccountPicker
                    id="paid_to"
                    value={form.paid_to_payment_account_id}
                    onChange={(v) => set("paid_to_payment_account_id", v)}
                    invalid={!!errors.paid_to_payment_account_id}
                  />
                </FormField>
              )}
              <CategorySelect
                group="payment_method"
                label="Method"
                required
                value={form.method}
                onChange={(v) => set("method", v)}
                error={errors.method_category_id ?? errors.method_other_text}
              />
            </div>

            <div className="grid gap-4 sm:grid-cols-3">
              <FormField id="amount" label={`Amount${isTransfer ? " sent" : ""} (${currency})`} required error={amountError ?? errors.amount}>
                <Input
                  id="amount"
                  inputMode="decimal"
                  className="tabular text-right"
                  value={form.amount}
                  aria-invalid={!!(amountError ?? errors.amount)}
                  onChange={(e) => set("amount", e.target.value.trim())}
                />
              </FormField>
              {currency !== base && (
                <FormField
                  id="exchange_rate"
                  label={`Rate 1 ${currency} = ? ${base}`}
                  error={errors.exchange_rate}
                  hint={rateHint(form.exchange_rate, rateLookup.data, rateLookup.isError)}
                >
                  <Input
                    id="exchange_rate"
                    inputMode="decimal"
                    className="tabular text-right"
                    value={form.exchange_rate}
                    placeholder={rateLookup.data ? trimZeros(rateLookup.data.rate) : "required"}
                    onChange={(e) => set("exchange_rate", e.target.value.trim())}
                  />
                </FormField>
              )}
              <FormField
                id="fee_amount"
                label={`Fee (${currency})`}
                error={errors.fee_amount}
                hint={form.fee_amount ? (form.fee_paid_by === "company" ? "Recorded as our expense" : "Paid by the other side; not posted") : "Processor or bank fee, if any"}
              >
                <div className="flex gap-2">
                  <Input
                    id="fee_amount"
                    inputMode="decimal"
                    className="tabular text-right"
                    value={form.fee_amount}
                    onChange={(e) => set("fee_amount", e.target.value.trim())}
                  />
                  <Select
                    aria-label="Fee paid by"
                    className="w-28"
                    value={form.fee_paid_by}
                    onChange={(e) => set("fee_paid_by", e.target.value as "client" | "company")}
                  >
                    <option value="company">We pay</option>
                    <option value="client">{form.direction === "receive" ? "Client pays" : "They pay"}</option>
                  </Select>
                </div>
              </FormField>
            </div>

            {isTransfer && dst && (
              <div className="grid gap-4 sm:grid-cols-2">
                <FormField
                  id="received_amount"
                  label={`Amount received (${dst.currency})`}
                  error={errors.received_amount}
                  hint={crossCurrency ? "What actually arrived" : "Leave empty if it equals the amount sent"}
                >
                  <Input
                    id="received_amount"
                    inputMode="decimal"
                    className="tabular text-right"
                    value={form.received_amount}
                    onChange={(e) => set("received_amount", e.target.value.trim())}
                  />
                </FormField>
                {crossCurrency && dst.currency !== base && (
                  <FormField
                    id="received_exchange_rate"
                    label={`Rate 1 ${dst.currency} = ? ${base}`}
                    error={errors.received_exchange_rate}
                    hint={rateHint(form.received_exchange_rate, dstRateLookup.data, dstRateLookup.isError)}
                  >
                    <Input
                      id="received_exchange_rate"
                      inputMode="decimal"
                      className="tabular text-right"
                      placeholder={dstRateLookup.data ? trimZeros(dstRateLookup.data.rate) : "required"}
                      value={form.received_exchange_rate}
                      onChange={(e) => set("received_exchange_rate", e.target.value.trim())}
                    />
                  </FormField>
                )}
              </div>
            )}
          </CardContent>
        </Card>

        {!isTransfer && !isHirePayment && (
          <Card>
            <CardHeader>
              <CardTitle>Classification</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2">
              <CategorySelect
                group={form.direction === "receive" ? "income_category" : "expense_category"}
                label={form.direction === "receive" ? "Income category" : "Expense category"}
                required={ownOnly && form.direction === "pay"}
                value={form.category}
                onChange={(v) => set("category", v)}
                error={categoryError}
              />
              {!ownOnly && !groupOnly && (
              <FormField
                id="counter_account"
                label={form.direction === "receive" ? "Income account" : "Expense account"}
                error={errors.counter_account_id}
                hint="Optional: defaults from the category, project type or purpose."
              >
                <AccountPicker
                  id="counter_account"
                  value={form.counter_account_id}
                  onChange={(v) => set("counter_account_id", v)}
                  roots={form.direction === "receive" ? ["income", "equity", "liability"] : ["expense", "asset", "equity", "liability"]}
                  excludeMoney
                  placeholder="Use default"
                  invalid={!!errors.counter_account_id}
                />
              </FormField>
              )}
              <FormField id="project" label="Project" required={ownOnly && form.direction === "receive"} error={errors.project_id}
                hint={!ownOnly && form.direction === "pay" && selectedProject?.hire_name && hirePurpose ? (
                  <>
                    This project&apos;s hire is {selectedProject.hire_name}.{" "}
                    <button type="button" className="text-primary hover:underline" onClick={() => set("purpose", { category_id: hirePurpose.id, other_text: "" })}>Pay them instead?</button>
                  </>
                ) : undefined}>
                <ProjectPicker id="project" value={form.project_id} onChange={(v) => set("project_id", v)} />
              </FormField>
              {form.project_id && (taskChoices.data?.length || form.task_id) ? (
                <FormField id="task" label="Task" error={errors.task_id} hint="Optional: the project's task this money is for.">
                  <TaskPicker id="task" projectId={form.project_id} value={form.task_id} onChange={(v) => set("task_id", v)} invalid={!!errors.task_id} />
                </FormField>
              ) : null}
              {ownOnly && (
                <p className="text-sm text-muted-foreground sm:col-span-2" role="note">
                  {form.direction === "receive"
                    ? "Counted as your revenue in full, whatever the project's usual split. Choose one of your projects."
                    : "Recorded as your expense: it comes off your revenue for the salary period."}
                </p>
              )}
              {!ownOnly && form.direction === "pay" && purpose?.system_key !== "employee_salary" && !splitPicked && (
                <FormField id="employee" label={groupOnly ? "Employee" : "Employee (optional tag)"} hint={groupOnly ? "Someone in your group: it lowers their salary. Or leave empty and split it between people in your group below." : "Lowers this employee's salary (unless the expense category is marked Not in salary). To share the cost between several people, leave empty and use the expense split below."}>
                  <EmployeePicker id="employee" excludeHires value={form.employee_id} onChange={(v) => set("employee_id", v)} />
                </FormField>
              )}
            </CardContent>
          </Card>
        )}

        {!ownOnly && (requiresSplit || expenseSplit) && (
          <AllocationEditor
            kind={expenseSplit ? "expense" : "revenue"}
            mode={mode}
            onModeChange={(m) => {
              setSplitTouched(true);
              setMode(m);
            }}
            rows={splits}
            onChange={(rows) => {
              setSplitTouched(true);
              setSplits(rows);
            }}
            computed={preview.data?.allocations}
            eligible={expenseSplit ? preview.data?.base_amount : preview.data?.eligible_amount_base}
            baseCurrency={base}
            onUseProjectDefault={form.project_id ? () => void loadProjectDefault(form.project_id) : undefined}
            error={errors.allocations}
          />
        )}

        <Card>
          <CardHeader>
            <CardTitle>Reference</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2">
            <FormField id="reference_no" label="Reference number" error={errors.reference_no} hint="Bank reference, transaction hash…">
              <Input id="reference_no" value={form.reference_no} onChange={(e) => set("reference_no", e.target.value)} />
            </FormField>
            <FormField id="description" label="Description" className="sm:col-span-2">
              <Textarea id="description" value={form.description} onChange={(e) => set("description", e.target.value)} />
            </FormField>
          </CardContent>
        </Card>

        <div className="sticky bottom-0 z-10 -mx-4 flex flex-wrap items-center justify-end gap-2 border-t bg-background/95 px-4 py-3 backdrop-blur lg:-mx-8 lg:px-8">
          {entry && (
            <Button type="button" variant="ghost" className="mr-auto text-destructive" onClick={() => setConfirmDelete(true)}>
              <Trash2 /> Delete draft
            </Button>
          )}
          {Object.keys(serverErrors).length > 0 && (
            <span className="text-sm text-destructive">Fix: {Object.keys(serverErrors).map(fieldLabel).join(", ")}</span>
          )}
          <Button type="submit" variant="outline" loading={save.isPending && !confirmSubmit} disabled={!form.amount || !!amountError}>
            <Save /> Save draft
          </Button>
          {canSubmit && (
            <Button type="button" disabled={!ready} onClick={() => setConfirmSubmit(true)}>
              <Send /> Submit
            </Button>
          )}
        </div>
      </form>

      <div className="flex flex-col gap-6 xl:sticky xl:top-20 xl:self-start">
        <PostingPreview preview={previewable ? preview.data : undefined} loading={preview.isFetching} />
      </div>

      <ConfirmDialog
        open={confirmSubmit}
        onOpenChange={setConfirmSubmit}
        title="Submit this payment?"
        confirmLabel="Submit and post"
        description={
          <div className="flex flex-col gap-2">
            <p>
              {form.direction === "receive" ? "Receive" : form.direction === "pay" ? "Pay" : "Transfer"}{" "}
              <strong className="tabular">
                {formatAmount(form.amount, precision)} {currency}
              </strong>{" "}
              on {form.posting_date}. This posts to the ledger immediately.
            </p>
            <p>Submitted payments can&apos;t be edited; to correct one you cancel it and enter it again.</p>
          </div>
        }
        onConfirm={onSubmit}
      />
      {entry && (
        <ConfirmDialog
          open={confirmDelete}
          onOpenChange={setConfirmDelete}
          title={`Delete draft ${entry.number}?`}
          description="Drafts have no accounting effect, so deleting one is safe."
          confirmLabel="Delete"
          destructive
          onConfirm={async () => {
            try {
              await api.delete(`/payment-entries/${entry.id}`);
              qc.invalidateQueries({ queryKey: ["payment-entries"] });
              toast.success("Draft deleted");
              router.replace("/accounting/payment-entries");
            } catch (err) {
              toast.error(err instanceof ApiError ? err.message : "Could not delete");
              throw err;
            }
          }}
        />
      )}
    </div>
  );
}

/** Employee picker that returns the employee's financial party id (what salary payments reference). */
function EmployeePartyPicker({ value, onChange }: { value: string | null; onChange: (partyId: string | null) => void }) {
  const employees = useEmployees();
  const selected = employees.data?.find((e) => e.party_id === value);
  return (
    <EmployeePicker
      id="party"
      excludeHires
      value={selected?.id ?? null}
      onChange={(employeeId) => onChange(employees.data?.find((e) => e.id === employeeId)?.party_id ?? null)}
    />
  );
}

/** Salary payments: what the employee is owed, and which period this pays (default: oldest unpaid first). */
function SalaryTarget({
  employeeId,
  value,
  onChange,
  onUseAmount,
  error,
}: {
  employeeId: string | undefined;
  value: string | null;
  onChange: (periodId: string | null) => void;
  onUseAmount: (amount: string) => void;
  error?: string;
}) {
  const salary = useQuery({
    queryKey: ["employee-salary", employeeId],
    queryFn: () => api.get<EmployeeSalary>(`/employees/${employeeId}/salary`),
    enabled: !!employeeId,
    retry: false,
  });
  if (!employeeId || salary.isError) return null;
  const s = salary.data;
  const open = s?.statements.filter((x) => sign(subtract(x.calculated, x.paid)) > 0) ?? [];
  const owed = s && sign(s.balance) > 0 ? s.balance : null;
  return (
    <div className="flex flex-col gap-3 rounded-md border bg-muted/40 p-3 text-sm">
      {!s ? (
        <span className="text-muted-foreground">Loading salary balance…</span>
      ) : (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <span>
            Salary balance:{" "}
            <strong className="tabular">{formatAmount(s.balance)}</strong>{" "}
            <span className="text-muted-foreground">{sign(s.balance) > 0 ? "owed to them" : sign(s.balance) < 0 ? "paid ahead" : "settled"}</span>
          </span>
          {owed && (
            <Button type="button" variant="link" size="sm" className="h-auto p-0" onClick={() => onUseAmount(owed)}>
              Pay the full balance
            </Button>
          )}
        </div>
      )}
      <FormField id="salary_period" label="Pays salary for" error={error} hint="Leave on automatic to pay the oldest unpaid period first.">
        <Select id="salary_period" value={value ?? ""} onChange={(e) => onChange(e.target.value || null)}>
          <option value="">Automatic (oldest unpaid first)</option>
          {(s?.statements ?? [])
            .filter((x) => open.includes(x) || x.period_id === value)
            .map((x) => (
              <option key={x.period_id} value={x.period_id}>
                {x.period_label}: {formatAmount(x.calculated)} calculated, {formatAmount(x.paid)} paid
              </option>
            ))}
        </Select>
      </FormField>
    </div>
  );
}
