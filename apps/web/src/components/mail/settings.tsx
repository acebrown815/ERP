"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Lock } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { FormField } from "@/components/erp/form-field";
import { errorText } from "@/components/mail/folders";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Textarea } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import { useMe } from "@/lib/session";
import type { MailAccount, Mailbox } from "@/lib/types";

// ---- connecting -----------------------------------------------------------------------------------

export function ConnectForm({ mailbox, onDone }: { mailbox: Mailbox; onDone?: () => void }) {
  const me = useMe();
  const qc = useQueryClient();
  const current = mailbox.account;
  const [email, setEmail] = useState(current?.email ?? (me.email.endsWith("@chonryong.com") ? me.email : ""));
  const [name, setName] = useState(current?.display_name ?? me.full_name);
  const [password, setPassword] = useState("");
  const [username, setUsername] = useState(current && current.username !== current.email ? current.username : "");
  const [advanced, setAdvanced] = useState(!!username);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const save = useMutation({
    mutationFn: () => api.put<MailAccount>("/mail/account", { email, password, display_name: name, username: username || null, signature: current?.signature ?? "" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["mail"] });
      toast.success("Mailbox connected");
      onDone?.();
    },
    onError: (err) => {
      if (err instanceof ApiError) setErrors(err.fieldErrors());
      toast.error(errorText(err, "Could not connect"));
    },
  });
  return (
    <form className="flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <FormField id="mc_email" label="Email address" required error={errors.email}>
        <Input id="mc_email" type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@chonryong.com" />
      </FormField>
      <FormField id="mc_password" label="Mailbox password" required error={errors.password} hint="The password of your Namecheap Private Email mailbox, not your ERP password.">
        <Input id="mc_password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
      </FormField>
      <FormField id="mc_name" label="Your name, as recipients see it" required>
        <Input id="mc_name" value={name} onChange={(e) => setName(e.target.value)} />
      </FormField>
      {advanced ? (
        <FormField id="mc_user" label="Mail server sign-in" hint="Only if it isn't your email address.">
          <Input id="mc_user" value={username} onChange={(e) => setUsername(e.target.value)} />
        </FormField>
      ) : (
        <Button type="button" variant="link" size="sm" className="h-auto w-fit p-0" onClick={() => setAdvanced(true)}>My sign-in isn&apos;t my email address</Button>
      )}
      <p className="flex items-start gap-2 rounded-md border bg-muted/40 p-3 text-xs text-muted-foreground">
        <Lock className="mt-0.5 size-3.5 shrink-0" aria-hidden />
        <span>Only you can see this mailbox. Administrators can&apos;t open it. Your password is stored encrypted and is used only to reach {mailbox.server.imap.split(":")[0]}.</span>
      </p>
      <Button type="submit" className="w-fit" loading={save.isPending} disabled={!email || !password || !name}>{current ? "Save and reconnect" : "Connect mailbox"}</Button>
    </form>
  );
}

export function MailSettings({ mailbox, onClose }: { mailbox: Mailbox; onClose: () => void }) {
  const qc = useQueryClient();
  const account = mailbox.account!;
  const [name, setName] = useState(account.display_name);
  const [signature, setSignature] = useState(account.signature);
  const [reconnect, setReconnect] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const save = useMutation({
    mutationFn: () => api.patch("/mail/account", { display_name: name, signature }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["mail"] }); toast.success("Saved"); onClose(); },
    onError: (err) => toast.error(errorText(err, "Could not save")),
  });
  const remove = useMutation({
    mutationFn: () => api.delete("/mail/account"),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["mail"] }); toast.success("Mailbox removed from the ERP"); onClose(); },
    onError: (err) => toast.error(errorText(err, "Could not remove")),
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Mail settings</DialogTitle>
          <DialogDescription>{account.email}</DialogDescription>
        </DialogHeader>
        {reconnect ? <ConnectForm mailbox={mailbox} onDone={onClose} /> : (
          <div className="flex flex-col gap-4">
            <FormField id="ms_name" label="Your name, as recipients see it"><Input id="ms_name" value={name} onChange={(e) => setName(e.target.value)} /></FormField>
            <FormField id="ms_sig" label="Signature" hint="Added below new emails and replies."><Textarea id="ms_sig" rows={4} value={signature} onChange={(e) => setSignature(e.target.value)} /></FormField>
            {account.signs_in_with_erp ? (
              <p className="flex items-start gap-2 rounded-md border bg-muted/40 p-3 text-xs text-muted-foreground">
                <Lock className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                <span>This mailbox connects when you sign in to the ERP, with the same password. To change the password, change it in your mailbox (Namecheap Private Email webmail), then sign in here with the new one.</span>
              </p>
            ) : (
              <div className="flex flex-wrap gap-2">
                <Button variant="outline" size="sm" onClick={() => setReconnect(true)}>Change password</Button>
                <Button variant="outline" size="sm" className="text-destructive" onClick={() => setConfirm(true)}>Remove mailbox</Button>
              </div>
            )}
            <DialogFooter>
              <Button variant="outline" onClick={onClose}>Cancel</Button>
              <Button loading={save.isPending} onClick={() => save.mutate()}>Save</Button>
            </DialogFooter>
          </div>
        )}
        {confirm && (
          <ConfirmDialog
            open
            title="Remove your mailbox from the ERP?"
            description="Your saved password and the copy of your mail here are deleted. Nothing changes on the mail server: your email stays there."
            confirmLabel="Remove"
            destructive
            onConfirm={() => remove.mutate()}
            onOpenChange={(o) => !o && setConfirm(false)}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}
