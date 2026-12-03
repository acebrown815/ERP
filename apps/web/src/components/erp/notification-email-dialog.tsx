"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Checkbox } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import type { EmailPrefs } from "@/lib/types";

/** From the bell: which notifications this person also gets by email, when still unread after 10 minutes. */
export function NotificationEmailDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["notifications", "email"], queryFn: () => api.get<EmailPrefs>("/notifications/email"), enabled: open });
  const save = useMutation({
    mutationFn: (groups: Record<string, boolean>) => api.put<EmailPrefs>("/notifications/email", { groups }),
    onSuccess: (p) => qc.setQueryData(["notifications", "email"], p),
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not save"),
  });
  const p = q.data;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Email notifications</DialogTitle>
          <DialogDescription>
            {p ? <>Sent to <span className="font-medium text-foreground">{p.email}</span> when a notification is still unread here after 10 minutes.</> : "Which notifications you also get by email."}
          </DialogDescription>
        </DialogHeader>
        {q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : !p ? (
          <TableSkeleton rows={4} />
        ) : (
          <div className="flex flex-col gap-3">
            {!p.sender_on && (
              <p className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm">
                Notification emails aren&apos;t switched on yet: an administrator sets them up in Settings → Notifications. Your choices are kept until then.
              </p>
            )}
            {p.groups.map((g) => (
              <label key={g.key} className="flex cursor-pointer items-start gap-3 rounded-md border p-3 hover:bg-accent/40">
                <Checkbox
                  className="mt-0.5"
                  checked={g.on}
                  disabled={save.isPending}
                  onChange={(e) => save.mutate({ [g.key]: e.target.checked })}
                />
                <span className="flex flex-col">
                  <span className="text-sm font-medium">{g.label}</span>
                  <span className="text-xs text-muted-foreground">{g.description}</span>
                </span>
              </label>
            ))}
            <p className="text-xs text-muted-foreground">New mail never comes as a second email, and everything still shows under the bell.</p>
          </div>
        )}
        <DialogFooter>
          <Button onClick={() => onOpenChange(false)}>Done</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
