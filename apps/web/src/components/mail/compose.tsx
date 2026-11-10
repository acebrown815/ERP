"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Paperclip, Send, X } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { FormField } from "@/components/erp/form-field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Textarea } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import type { MailAccount, MailAddress, MailMessage } from "@/lib/types";

export type ComposeMode =
  | { kind: "new"; to?: string }
  | { kind: "reply" | "replyAll" | "forward"; message: MailMessage };

export function formatAddress(a: MailAddress): string {
  return a.name ? `"${a.name.replace(/"/g, "")}" <${a.email}>` : a.email;
}

function prefixed(prefix: string, subject: string): string {
  return new RegExp(`^${prefix}:`, "i").test(subject.trim()) ? subject : `${prefix}: ${subject}`;
}

function quoted(m: MailMessage): string {
  const who = m.from_name ? `${m.from_name} <${m.from_addr}>` : m.from_addr;
  const lines = (m.body_text || "").split("\n").map((l) => `> ${l}`).join("\n");
  return `\n\nOn ${new Date(m.sent_at).toLocaleString()}, ${who} wrote:\n${lines}`;
}

function forwarded(m: MailMessage): string {
  return [
    "",
    "",
    "---------- Forwarded message ----------",
    `From: ${m.from_name ? `${m.from_name} <${m.from_addr}>` : m.from_addr}`,
    `Date: ${new Date(m.sent_at).toLocaleString()}`,
    `Subject: ${m.subject}`,
    `To: ${m.to_addrs.map(formatAddress).join(", ")}`,
    "",
    m.body_text,
  ].join("\n");
}

function initial(mode: ComposeMode, account: MailAccount) {
  const sig = account.signature ? `\n\n-- \n${account.signature}` : "";
  if (mode.kind === "new") return { to: mode.to ?? "", cc: "", subject: "", body: sig };
  const m = mode.message;
  const me = account.email.toLowerCase();
  if (mode.kind === "forward") return { to: "", cc: "", subject: prefixed("Fwd", m.subject), body: sig + forwarded(m) };
  const sender = m.reply_to.length ? m.reply_to : [{ name: m.from_name, email: m.from_addr }];
  const to = mode.kind === "replyAll" ? [...sender, ...m.to_addrs] : sender;
  const unique = (list: MailAddress[]) => list.filter((a, i) => a.email.toLowerCase() !== me && list.findIndex((b) => b.email.toLowerCase() === a.email.toLowerCase()) === i);
  const toList = unique(to);
  const cc = mode.kind === "replyAll" ? unique(m.cc_addrs).filter((a) => !toList.some((t) => t.email.toLowerCase() === a.email.toLowerCase())) : [];
  return { to: toList.map(formatAddress).join(", "), cc: cc.map(formatAddress).join(", "), subject: prefixed("Re", m.subject), body: sig + quoted(m) };
}

/** Recipients box with suggestions for the address being typed (people you've emailed, then colleagues). */
function Recipients({ id, label, value, onChange, error }: { id: string; label: string; value: string; onChange: (v: string) => void; error?: string }) {
  const typing = value.split(",").pop()?.trim() ?? "";
  const [focused, setFocused] = useState(false);
  const q = useQuery({
    queryKey: ["mail", "contacts", typing],
    queryFn: () => api.get<MailAddress[]>("/mail/contacts", { q: typing }),
    enabled: focused && typing.length >= 2 && !typing.includes("@"),
    staleTime: 60_000,
  });
  const pick = (a: MailAddress) => {
    const parts = value.split(",");
    parts[parts.length - 1] = ` ${formatAddress(a)}`;
    onChange(`${parts.join(",").trim()}, `);
  };
  return (
    <FormField id={id} label={label} error={error}>
      <Input id={id} value={value} autoComplete="off" onFocus={() => setFocused(true)} onBlur={() => setTimeout(() => setFocused(false), 150)} onChange={(e) => onChange(e.target.value)} />
      {focused && !!q.data?.length && (
        <ul role="listbox" aria-label={`Suggestions for ${label}`} className="rounded-md border bg-card p-1 text-sm shadow-sm">
          {q.data.slice(0, 5).map((a) => (
            <li key={a.email}>
              <button type="button" role="option" aria-selected={false} className="w-full rounded px-2 py-1 text-left hover:bg-muted" onMouseDown={(e) => e.preventDefault()} onClick={() => pick(a)}>
                {a.name ? <><span className="font-medium">{a.name}</span> <span className="text-muted-foreground">{a.email}</span></> : a.email}
              </button>
            </li>
          ))}
        </ul>
      )}
    </FormField>
  );
}

export function Compose({ mode, account, onClose }: { mode: ComposeMode; account: MailAccount; onClose: () => void }) {
  const qc = useQueryClient();
  const start = initial(mode, account);
  const [to, setTo] = useState(start.to);
  const [cc, setCc] = useState(start.cc);
  const [bcc, setBcc] = useState("");
  const [showCc, setShowCc] = useState(!!start.cc);
  const [subject, setSubject] = useState(start.subject);
  const [body, setBody] = useState(start.body);
  const [files, setFiles] = useState<File[]>([]);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const fileInput = useRef<HTMLInputElement>(null);
  const original = mode.kind === "new" ? null : mode.message;
  const forwardFiles = mode.kind === "forward" ? mode.message.attachments.filter((a) => !a.inline) : [];

  const send = useMutation({
    mutationFn: () => {
      const form = new FormData();
      form.append(
        "message",
        JSON.stringify({
          to, cc, bcc, subject, body,
          in_reply_to: mode.kind === "reply" || mode.kind === "replyAll" ? original?.id : null,
          forward_of: mode.kind === "forward" ? original?.id : null,
        }),
      );
      files.forEach((f) => form.append("files", f));
      return api.post("/mail/send", form);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["mail"] });
      toast.success("Sent");
      onClose();
    },
    onError: (err) => {
      if (err instanceof ApiError) {
        setErrors(err.fieldErrors());
        toast.error([err.message, ...err.errors.map((e) => e.message)].join(" · "));
      } else toast.error("Could not send");
    },
  });

  const title = mode.kind === "new" ? "New email" : mode.kind === "forward" ? "Forward" : "Reply";
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide className="max-h-[92vh] overflow-y-auto">
        <DialogHeader><DialogTitle>{title}</DialogTitle></DialogHeader>
        <form className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); send.mutate(); }}>
          <p className="text-xs text-muted-foreground">From {account.display_name} &lt;{account.email}&gt;</p>
          <Recipients id="mail_to" label="To" value={to} onChange={setTo} error={errors.to} />
          {showCc ? (
            <>
              <Recipients id="mail_cc" label="Cc" value={cc} onChange={setCc} error={errors.cc} />
              <Recipients id="mail_bcc" label="Bcc" value={bcc} onChange={setBcc} error={errors.bcc} />
            </>
          ) : (
            <Button type="button" variant="link" size="sm" className="h-auto w-fit p-0" onClick={() => setShowCc(true)}>Add Cc / Bcc</Button>
          )}
          <FormField id="mail_subject" label="Subject"><Input id="mail_subject" value={subject} maxLength={998} onChange={(e) => setSubject(e.target.value)} /></FormField>
          <FormField id="mail_body" label="Message" error={errors.body}>
            <Textarea id="mail_body" rows={12} value={body} onChange={(e) => setBody(e.target.value)} autoFocus={mode.kind !== "forward"} />
          </FormField>
          {(files.length > 0 || forwardFiles.length > 0) && (
            <ul className="flex flex-wrap gap-2 text-sm">
              {forwardFiles.map((a) => <li key={`fw-${a.index}`} className="rounded-md border bg-muted/40 px-2 py-1">{a.filename}</li>)}
              {files.map((f, i) => (
                <li key={`${f.name}-${i}`} className="flex items-center gap-1 rounded-md border bg-muted/40 px-2 py-1">
                  {f.name}
                  <button type="button" aria-label={`Remove ${f.name}`} onClick={() => setFiles((list) => list.filter((_, j) => j !== i))}><X className="size-3.5" /></button>
                </li>
              ))}
            </ul>
          )}
          {errors.attachments && <p role="alert" className="text-xs text-destructive">{errors.attachments}</p>}
          <input ref={fileInput} type="file" multiple hidden aria-label="Attach files" onChange={(e) => { const picked = Array.from(e.target.files ?? []); setFiles((list) => [...list, ...picked]); e.target.value = ""; }} />
          <DialogFooter className="sm:justify-between">
            <Button type="button" variant="outline" onClick={() => fileInput.current?.click()}><Paperclip /> Attach</Button>
            <div className="flex gap-2">
              <Button type="button" variant="outline" onClick={onClose}>Discard</Button>
              <Button type="submit" loading={send.isPending}><Send /> Send</Button>
            </div>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
