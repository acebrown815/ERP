"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { FormField } from "@/components/erp/form-field";
import { KIND, type Kind, RATE, type Rate, STATUS, type Status } from "@/components/platform-bids/shared";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Select, Textarea } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import type { PlatformBid, PlatformBidOptions } from "@/lib/types";

type Form = {
  employee_id: string;
  bid_date: string;
  platform_id: string;
  account: string;
  kind: Kind;
  title: string;
  url: string;
  client: string;
  rate_type: Rate;
  amount: string;
  currency: string;
  connects: string;
  status: Status;
  notes: string;
};

const today = () => new Date().toLocaleDateString("en-CA");
/** As the API's default_kind: a proposal on a freelance site, an application anywhere else. */
const kindFor = (p: { kind?: string } | undefined): Kind => (p?.kind === "freelance" ? "proposal" : "application");

/** Add or change a bid. The fields are the import template's columns, in the same order: Date, Platform, Title, Link
 * and Status up front; the rest, which is optional, under "More details". */
export function BidDialog({ bid, options, onClose }: { bid: PlatformBid | null; options: PlatformBidOptions; onClose: () => void }) {
  const qc = useQueryClient();
  const firstPlatform = options.platforms[0];
  const [form, setForm] = useState<Form>({
    employee_id: bid?.employee_id ?? options.me ?? "",
    bid_date: bid?.bid_date ?? today(),
    platform_id: bid?.platform_id ?? firstPlatform?.id ?? "",
    account: bid?.account ?? "",
    kind: (bid?.kind as Kind) ?? kindFor(firstPlatform),
    title: bid?.title ?? "",
    url: bid?.url ?? "",
    client: bid?.client ?? "",
    rate_type: (bid?.rate_type as Rate) ?? "none",
    amount: bid?.amount ? String(Number(bid.amount)) : "",
    currency: bid?.currency ?? "USD",
    connects: bid?.connects?.toString() ?? "",
    status: (bid?.status as Status) ?? "submitted",
    notes: bid?.notes ?? "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [deleting, setDeleting] = useState(false);
  const [kindChosen, setKindChosen] = useState(!!bid);
  // Open when editing a bid that has any of the optional details.
  const [more, setMore] = useState(
    !!bid && !!(bid.account || bid.client || bid.amount || bid.connects || bid.notes || (bid.rate_type && bid.rate_type !== "none")),
  );
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((f) => ({ ...f, [k]: v }));
  const platform = options.platforms.find((p) => p.id === form.platform_id);
  // A bid on a platform that has since been switched off keeps it in the list.
  const platforms = bid && !platform ? [...options.platforms, { id: bid.platform_id, name: bid.platform_name, uses_connects: false }] : options.platforms;

  const done = () => {
    qc.invalidateQueries({ queryKey: ["platform-bids"] });
    onClose();
  };
  const save = useMutation({
    mutationFn: () => {
      const body = {
        ...(options.record_for_others && form.employee_id ? { employee_id: form.employee_id } : {}),
        bid_date: form.bid_date,
        platform_id: form.platform_id,
        account: form.account.trim() || null,
        kind: form.kind,
        title: form.title.trim(),
        url: form.url.trim() || null,
        client: form.client.trim() || null,
        rate_type: form.rate_type,
        amount: form.amount.trim() === "" ? null : form.amount.trim(),
        currency: form.currency.trim().toUpperCase() || "USD",
        connects: platform?.uses_connects && form.connects !== "" ? Number(form.connects) : null,
        status: form.status,
        notes: form.notes.trim() || null,
      };
      return bid ? api.patch<PlatformBid>(`/platform-bids/${bid.id}`, { version: bid.version, ...body }) : api.post<PlatformBid>("/platform-bids", body);
    },
    onSuccess: () => {
      toast.success(bid ? "Bid updated" : "Bid added");
      done();
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setErrors(err.fieldErrors());
        if (!err.errors.length) toast.error(err.message);
      }
    },
  });
  const remove = useMutation({
    mutationFn: () => api.delete(`/platform-bids/${bid!.id}`),
    onSuccess: () => {
      toast.success("Bid deleted");
      done();
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not delete"),
  });

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide>
        <DialogHeader>
          <DialogTitle>{bid ? "Edit bid" : "Add a bid"}</DialogTitle>
          <DialogDescription>A proposal or application on Upwork, an AI-training platform or anywhere else. Change the status as it moves.</DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4 sm:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          {options.record_for_others && (
            <FormField id="pb_person" label="Person" required error={errors.employee_id} className="sm:col-span-2">
              <Select id="pb_person" value={form.employee_id} onChange={(e) => set("employee_id", e.target.value)}>
                <option value="">Choose…</option>
                {options.people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </Select>
            </FormField>
          )}
          <FormField id="pb_date" label="Date" required error={errors.bid_date}>
            <Input id="pb_date" type="date" max={today()} value={form.bid_date} onChange={(e) => set("bid_date", e.target.value)} />
          </FormField>
          <FormField id="pb_platform" label="Platform" required error={errors.platform_id}>
            <Select
              id="pb_platform"
              value={form.platform_id}
              onChange={(e) => {
                const id = e.target.value;
                setForm((f) => ({ ...f, platform_id: id, kind: kindChosen ? f.kind : kindFor(options.platforms.find((p) => p.id === id)) }));
              }}
            >
              {platforms.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          </FormField>
          <FormField id="pb_title" label="Title" required error={errors.title} className="sm:col-span-2" hint="The job, project or role.">
            <Input id="pb_title" value={form.title} maxLength={300} onChange={(e) => set("title", e.target.value)} />
          </FormField>
          <FormField id="pb_url" label="Link" error={errors.url}>
            <Input id="pb_url" type="url" placeholder="https://" value={form.url} maxLength={1000} onChange={(e) => set("url", e.target.value)} />
          </FormField>
          <FormField id="pb_status" label="Status" error={errors.status}>
            <Select id="pb_status" value={form.status} onChange={(e) => set("status", e.target.value as Status)}>
              {(Object.keys(STATUS) as Status[]).map((s) => <option key={s} value={s}>{STATUS[s].label}</option>)}
            </Select>
          </FormField>
          <div className="sm:col-span-2">
            <button type="button" className="inline-flex items-center gap-1 text-sm text-primary hover:underline" aria-expanded={more} onClick={() => setMore((m) => !m)}>
              <ChevronDown className={`size-4 transition-transform ${more ? "rotate-180" : ""}`} aria-hidden />
              More details <span className="text-muted-foreground">(optional)</span>
            </button>
          </div>
          {more && (
            <>
              <FormField id="pb_client" label="Client" error={errors.client}>
                <Input id="pb_client" value={form.client} maxLength={200} onChange={(e) => set("client", e.target.value)} />
              </FormField>
              <FormField id="pb_account" label="Profile" error={errors.account} hint="Which of your profiles or accounts you used.">
                <Input id="pb_account" value={form.account} maxLength={120} onChange={(e) => set("account", e.target.value)} />
              </FormField>
              <FormField id="pb_kind" label="Type" error={errors.kind}>
                <Select
                  id="pb_kind"
                  value={form.kind}
                  onChange={(e) => {
                    setKindChosen(true);
                    set("kind", e.target.value as Kind);
                  }}
                >
                  {(Object.keys(KIND) as Kind[]).map((k) => <option key={k} value={k}>{KIND[k]}</option>)}
                </Select>
              </FormField>
              <FormField id="pb_rate" label="Rate type" error={errors.rate_type}>
                <Select id="pb_rate" value={form.rate_type} onChange={(e) => set("rate_type", e.target.value as Rate)}>
                  {(Object.keys(RATE) as Rate[]).map((r) => <option key={r} value={r}>{RATE[r]}</option>)}
                </Select>
              </FormField>
              <div className="grid grid-cols-[1fr_6rem] gap-2">
                <FormField id="pb_amount" label={form.rate_type === "hourly" ? "Amount per hour" : "Amount"} error={errors.amount}>
                  <Input id="pb_amount" inputMode="decimal" className="tabular text-right" value={form.amount} disabled={form.rate_type === "none"}
                    onChange={(e) => set("amount", e.target.value.replace(/[^\d.]/g, ""))} />
                </FormField>
                <FormField id="pb_currency" label="Currency" error={errors.currency}>
                  <Input id="pb_currency" className="uppercase" maxLength={10} value={form.currency} onChange={(e) => set("currency", e.target.value)} />
                </FormField>
              </div>
              {platform?.uses_connects && (
                <FormField id="pb_connects" label="Credits" error={errors.connects} hint="Connects or credits spent on this bid.">
                  <Input id="pb_connects" inputMode="numeric" className="tabular text-right" value={form.connects}
                    onChange={(e) => set("connects", e.target.value.replace(/\D/g, ""))} />
                </FormField>
              )}
              <FormField id="pb_notes" label="Notes" error={errors.notes} className="sm:col-span-2">
                <Textarea id="pb_notes" rows={3} value={form.notes} maxLength={5000} onChange={(e) => set("notes", e.target.value)} />
              </FormField>
            </>
          )}
          <DialogFooter className="sm:col-span-2">
            {bid?.can_edit && (
              <Button type="button" variant="ghost" className="mr-auto text-destructive" onClick={() => setDeleting(true)}><Trash2 /> Delete</Button>
            )}
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" loading={save.isPending} disabled={!form.title.trim() || !form.platform_id}>{bid ? "Save" : "Add bid"}</Button>
          </DialogFooter>
        </form>
        {deleting && (
          <ConfirmDialog open onOpenChange={setDeleting} title="Delete this bid?" description="It is removed from everyone's figures." confirmLabel="Delete" destructive onConfirm={() => remove.mutateAsync()} />
        )}
      </DialogContent>
    </Dialog>
  );
}
