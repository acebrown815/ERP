"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { PLATFORM_KIND, type PlatformKind } from "@/components/platform-bids/shared";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Checkbox, Input, Select } from "@/components/ui/input";
import { Badge, Card } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import type { BidPlatform } from "@/lib/types";

/** Settings → Bid Platforms: the platforms people choose from when they record a bid. */
export default function BidPlatformsPage() {
  const platforms = useQuery({ queryKey: ["platform-bids", "platforms"], queryFn: () => api.get<BidPlatform[]>("/bid-platforms") });
  const [editing, setEditing] = useState<BidPlatform | "new" | null>(null);
  if (platforms.isError) return <ErrorState error={platforms.error} onRetry={() => platforms.refetch()} />;
  return (
    <>
      <PageHeader
        title="Bid platforms"
        description="The platforms people choose from when they record a bid. Switch one off to stop offering it; its bids stay."
        actions={<Button onClick={() => setEditing("new")}><Plus /> Add platform</Button>}
      />
      <Card>
        {!platforms.data ? <TableSkeleton /> : (
          <Table>
            <THead>
              <TR><TH>Name</TH><TH>Kind</TH><TH>Connects</TH><TH>Order</TH><TH>Status</TH><TH><span className="sr-only">Edit</span></TH></TR>
            </THead>
            <TBody>
              {platforms.data.map((p) => (
                <TR key={p.id}>
                  <TD className="font-medium">
                    {p.name}
                    {p.website && <a href={p.website} target="_blank" rel="noopener noreferrer" className="block text-xs font-normal text-muted-foreground hover:underline">{p.website.replace(/^https?:\/\//, "")}</a>}
                  </TD>
                  <TD>{PLATFORM_KIND[p.kind as PlatformKind] ?? p.kind}</TD>
                  <TD>{p.uses_connects ? "Yes" : "—"}</TD>
                  <TD className="tabular">{p.position}</TD>
                  <TD>{p.is_active ? <Badge variant="success">Active</Badge> : <Badge variant="muted">Off</Badge>}</TD>
                  <TD className="text-right"><Button variant="ghost" size="icon" aria-label={`Edit ${p.name}`} onClick={() => setEditing(p)}><Pencil /></Button></TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
      </Card>
      {editing && <PlatformDialog platform={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
    </>
  );
}

function PlatformDialog({ platform, onClose }: { platform: BidPlatform | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState({
    name: platform?.name ?? "",
    kind: (platform?.kind as PlatformKind) ?? "freelance",
    website: platform?.website ?? "",
    uses_connects: platform?.uses_connects ?? false,
    is_active: platform?.is_active ?? true,
    position: platform?.position ?? 100,
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const save = useMutation({
    mutationFn: () => {
      const body = { ...form, name: form.name.trim(), website: form.website.trim() || null };
      return platform ? api.patch<BidPlatform>(`/bid-platforms/${platform.id}`, { version: platform.version, ...body }) : api.post<BidPlatform>("/bid-platforms", body);
    },
    onSuccess: (p) => {
      qc.invalidateQueries({ queryKey: ["platform-bids"] });
      toast.success(platform ? `${p.name} updated` : `${p.name} added`);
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
          <DialogTitle>{platform ? `Edit ${platform.name}` : "Add a platform"}</DialogTitle>
          <DialogDescription>Imports match platforms by name, so use the name people write in their sheets.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField id="bp_name" label="Name" required error={errors.name}>
            <Input id="bp_name" value={form.name} maxLength={80} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </FormField>
          <FormField id="bp_kind" label="Kind" error={errors.kind}>
            <Select id="bp_kind" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value as PlatformKind })}>
              {(Object.keys(PLATFORM_KIND) as PlatformKind[]).map((k) => <option key={k} value={k}>{PLATFORM_KIND[k]}</option>)}
            </Select>
          </FormField>
          <FormField id="bp_web" label="Website" error={errors.website}>
            <Input id="bp_web" type="url" placeholder="https://" value={form.website} maxLength={200} onChange={(e) => setForm({ ...form, website: e.target.value })} />
          </FormField>
          <FormField id="bp_pos" label="Order" error={errors.position} hint="Lower comes first in lists.">
            <Input id="bp_pos" type="number" min={0} max={1000} value={form.position} onChange={(e) => setForm({ ...form, position: Number(e.target.value) })} />
          </FormField>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <Checkbox checked={form.uses_connects} onChange={(e) => setForm({ ...form, uses_connects: e.target.checked })} />
          Bids cost Connects (as on Upwork)
        </label>
        <label className="flex items-center gap-2 text-sm">
          <Checkbox checked={form.is_active} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} />
          Offered for new bids
        </label>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button loading={save.isPending} disabled={!form.name.trim()} onClick={() => save.mutate()}>{platform ? "Save" : "Add platform"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
