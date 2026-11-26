"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Trash2, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { FormField } from "@/components/erp/form-field";
import { ErrorState } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import type { ContactOutState } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const failed = (fallback: string) => (err: unknown) => toast.error(err instanceof ApiError ? err.message : fallback);
export const credit = (v: number | null | undefined) => (v === null || v === undefined ? "—" : v.toLocaleString());

/** The ContactOut state (key set?, credits left), shared by the key card and the ContactOut search tab. */
export function useContactOut() {
  return useQuery({ queryKey: ["dev-search", "contactout"], queryFn: () => api.get<ContactOutState>("/dev-search/contactout") });
}

/** Sourcing → Keys & Proxies: the ContactOut key, below the GitHub tokens. */
export function ContactOutKeySection() {
  const q = useContactOut();
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!q.data) return null;
  return (
    <section id="contactout" aria-label="ContactOut key" className="scroll-mt-20">
      <KeyCard state={q.data} />
    </section>
  );
}

/** The company key: shown only by its last 4 characters; administrators set, replace and remove it. */
function KeyCard({ state }: { state: ContactOutState }) {
  const qc = useQueryClient();
  const [key, setKey] = useState("");
  const [editing, setEditing] = useState(false);
  const [removing, setRemoving] = useState(false);
  const save = useMutation({
    mutationFn: () => api.put<ContactOutState>("/dev-search/contactout/key", { key }),
    onSuccess: (s) => {
      qc.setQueryData(["dev-search", "contactout"], s);
      setKey("");
      setEditing(false);
      toast.success("ContactOut key saved");
    },
    onError: failed("Could not save the key"),
  });
  const remove = useMutation({
    mutationFn: () => api.delete("/dev-search/contactout/key"),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["dev-search", "contactout"] });
      toast.success("ContactOut key removed");
    },
    onError: failed("Could not remove the key"),
  });
  const c = state.credits;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          <KeyRound className="size-4" aria-hidden /> ContactOut key
          {state.configured ? <Badge variant="success">Set: …{state.hint}</Badge> : <Badge variant="muted">Not set</Badge>}
        </CardTitle>
        <CardDescription>
          The company&apos;s key for ContactOut searches (Sourcing → Developers → ContactOut search): one for everyone, kept encrypted and never shown again.
          {state.configured && state.updated_at && ` Saved ${formatDateTime(state.updated_at)}.`}
          {!state.can_manage && !state.configured && " An administrator adds it."}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {state.configured && c && (
          c.error ? (
            <p className="flex items-start gap-2 text-sm text-destructive"><TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden /> Credits unknown: {c.error}</p>
          ) : (
            <dl className="grid max-w-md grid-cols-3 gap-3 text-sm">
              <div><dt className="text-muted-foreground">Search credits left</dt><dd className="text-lg font-semibold tabular">{credit(c.search)}</dd></div>
              <div><dt className="text-muted-foreground">Email credits left</dt><dd className="text-lg font-semibold tabular">{credit(c.email)}</dd></div>
              <div><dt className="text-muted-foreground">Phone credits left</dt><dd className="text-lg font-semibold tabular">{credit(c.phone)}</dd></div>
            </dl>
          )
        )}
        {state.can_manage && (!state.configured || editing ? (
          <form
            className="flex max-w-xl flex-col gap-3 sm:flex-row sm:items-end"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            <FormField id="co_key" label="API key" className="flex-1">
              <Input id="co_key" type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} placeholder="Your ContactOut API token" />
            </FormField>
            <div className="flex gap-2">
              <Button type="submit" disabled={!key.trim() || save.isPending} loading={save.isPending}>{state.configured ? "Replace" : "Save key"}</Button>
              {editing && <Button type="button" variant="outline" onClick={() => setEditing(false)}>Cancel</Button>}
            </div>
          </form>
        ) : (
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={() => setEditing(true)}><KeyRound /> Replace key</Button>
            <Button variant="ghost" size="sm" onClick={() => setRemoving(true)}><Trash2 /> Remove</Button>
          </div>
        ))}
      </CardContent>
      <ConfirmDialog
        open={removing}
        onOpenChange={setRemoving}
        title="Remove the ContactOut key?"
        description="Nobody can search ContactOut until a key is added again. People already saved stay in the developer list."
        confirmLabel="Remove"
        destructive
        onConfirm={() => remove.mutateAsync()}
      />
    </Card>
  );
}

