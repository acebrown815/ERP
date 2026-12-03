"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BellRing, CircleCheck, CircleX } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Checkbox, Input } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import type { NotificationSender, NotificationSenderTest } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

type Form = { enabled: boolean; from_address: string; from_name: string; username: string };

/** Settings → Notifications: the mailbox notification emails are sent from. People choose which ones they get from
 * the bell → Email settings. */
export default function NotificationSettingsPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["settings", "notifications"], queryFn: () => api.get<NotificationSender>("/settings/notifications") });
  const [form, setForm] = useState<Form>({ enabled: false, from_address: "", from_name: "", username: "" });
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [test, setTest] = useState<NotificationSenderTest | null>(null);
  useEffect(() => {
    if (q.data) setForm({ enabled: q.data.enabled, from_address: q.data.from_address, from_name: q.data.from_name, username: q.data.username });
  }, [q.data]);

  const save = useMutation({
    mutationFn: (next: Form) =>
      api.put<NotificationSender>("/settings/notifications", { version: q.data?.version ?? null, ...next, password: password || null }),
    onSuccess: (s) => {
      qc.setQueryData(["settings", "notifications"], s);
      setPassword("");
      setErrors({});
      setTest(null);
      toast.success(s.enabled ? "Notification emails are on" : "Saved; notification emails are off");
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setErrors(err.fieldErrors());
        toast.error(err.errors[0]?.message ?? err.message);
      } else toast.error("Could not save");
    },
  });
  const check = useMutation({
    mutationFn: () => api.post<NotificationSenderTest>("/settings/notifications/test"),
    onSuccess: (t) => {
      setTest(t);
      qc.invalidateQueries({ queryKey: ["settings", "notifications"] });
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.errors[0]?.message ?? err.message : "Could not send"),
  });

  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const s = q.data;
  if (!s) return <TableSkeleton />;
  const set = (patch: Partial<Form>) => setForm((f) => ({ ...f, ...patch }));
  const dirty =
    form.enabled !== s.enabled || form.from_address !== s.from_address || form.from_name !== s.from_name || form.username !== s.username || password !== "";

  return (
    <>
      <PageHeader title="Notifications" description="Notifications by email too: from one company mailbox, to each person's own address." />
      <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <BellRing className="size-4 text-primary" aria-hidden /> Sender
              {s.enabled ? <Badge variant="success">On</Badge> : <Badge variant="muted">Off</Badge>}
            </CardTitle>
            <CardDescription>The address can be an alias of the mailbox: it signs in to the mailbox and sends as the alias.</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            <label className="flex items-center gap-2 text-sm">
              <Checkbox checked={form.enabled} onChange={(e) => set({ enabled: e.target.checked })} /> Send notification emails
            </label>
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField id="n_from" label="Sent from" error={errors.from_address} hint="What people see, e.g. an alias.">
                <Input id="n_from" type="email" value={form.from_address} maxLength={254} onChange={(e) => set({ from_address: e.target.value })} />
              </FormField>
              <FormField id="n_name" label="Sender name" hint="Optional, e.g. ChonRyong ERP.">
                <Input id="n_name" value={form.from_name} maxLength={200} onChange={(e) => set({ from_name: e.target.value })} />
              </FormField>
              <FormField id="n_user" label="Mailbox it signs in to" error={errors.username} hint="The mailbox the alias belongs to.">
                <Input id="n_user" type="email" autoComplete="off" value={form.username} maxLength={254} onChange={(e) => set({ username: e.target.value })} />
              </FormField>
              <FormField
                id="n_password"
                label="Mailbox password"
                error={errors.password}
                hint={s.has_password ? "Saved; leave empty to keep it. Stored encrypted and never shown." : "Stored encrypted and never shown."}
              >
                <Input id="n_password" type="password" autoComplete="new-password" placeholder={s.has_password ? "••••••••" : ""} value={password} onChange={(e) => setPassword(e.target.value)} />
              </FormField>
            </div>
            <div className="flex flex-wrap justify-end gap-2">
              <Button variant="outline" disabled={!s.has_password || dirty} loading={check.isPending} onClick={() => check.mutate()} title="Sends a sample to your own address">
                Send test email
              </Button>
              <Button disabled={!dirty} loading={save.isPending} onClick={() => save.mutate(form)}>Save</Button>
            </div>
            {test && (
              <p className={`flex items-center gap-2 rounded-md border p-3 text-sm ${test.ok ? "border-success/40 bg-success/5" : "border-destructive/40 bg-destructive/5"}`}>
                {test.ok ? <CircleCheck className="size-4 text-success" aria-hidden /> : <CircleX className="size-4 text-destructive" aria-hidden />}
                {test.message}
              </p>
            )}
            <dl className="grid gap-1 border-t pt-4 text-sm sm:grid-cols-[10rem_1fr]">
              <dt className="text-muted-foreground">Last email sent</dt>
              <dd>{s.last_sent_at ? formatDateTime(s.last_sent_at) : "—"}</dd>
              {s.last_error && (
                <>
                  <dt className="text-muted-foreground">Last problem</dt>
                  <dd className="text-destructive">{s.last_error}{s.last_error_at ? ` (${formatDateTime(s.last_error_at)})` : ""}</dd>
                </>
              )}
              <dt className="text-muted-foreground">Links open</dt>
              <dd>{s.links_to ?? <span className="text-muted-foreground">No links (the site address isn&apos;t set)</span>}</dd>
            </dl>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>How it works</CardTitle></CardHeader>
          <CardContent className="flex flex-col gap-3 text-sm text-muted-foreground">
            <p>Everything still shows under the bell. A notification that is <strong className="text-foreground">still unread after 10 minutes</strong> is emailed to the person&apos;s sign-in address; several at once come as one email.</p>
            <p>By default: leave decisions, reminders, weekly reports and system problems. Watchlist findings only for those who choose them. New mail never comes twice. Each person changes this from the bell → <strong className="text-foreground">Email settings</strong>.</p>
            <p>Each notification is emailed at most once. Ones older than 2 hours aren&apos;t sent, so switching this on never sends old ones.</p>
          </CardContent>
        </Card>
      </div>
    </>
  );
}
