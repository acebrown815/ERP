"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Maximize2, Minimize2, Minus, Paperclip, Send, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { errorText, fileSize } from "@/components/mail/folders";
import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api";
import type { MailAccount, MailAddress, MailAttachment, MailDraft, MailMessage } from "@/lib/types";
import { cn } from "@/lib/utils";

export type ComposeMode =
  | { kind: "new"; to?: string }
  | { kind: "reply" | "replyAll" | "forward"; message: MailMessage }
  | { kind: "draft"; id: string };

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

type Fields = { to: string; cc: string; bcc: string; subject: string; body: string };

type Start = Fields & {
  title: string;
  draftId: string | null;
  draftFiles: MailAttachment[]; // already in the saved draft
  inReplyTo: string | null;
  forwardOf: string | null;
  forwardFiles: MailAttachment[]; // go along with a forward, until the first save makes them the draft's
};

function startFrom(mode: Exclude<ComposeMode, { kind: "draft" }>, account: MailAccount): Start {
  const sig = account.signature ? `\n\n-- \n${account.signature}` : "";
  const blank = { cc: "", bcc: "", draftId: null, draftFiles: [], inReplyTo: null, forwardOf: null, forwardFiles: [] };
  if (mode.kind === "new") return { ...blank, title: "New message", to: mode.to ?? "", subject: "", body: sig };
  const m = mode.message;
  if (mode.kind === "forward") {
    return { ...blank, title: "Forward", to: "", subject: prefixed("Fwd", m.subject), body: sig + forwarded(m), forwardOf: m.id, forwardFiles: m.attachments.filter((a) => !a.inline) };
  }
  const me = account.email.toLowerCase();
  const sender = m.reply_to.length ? m.reply_to : [{ name: m.from_name, email: m.from_addr }];
  const to = mode.kind === "replyAll" ? [...sender, ...m.to_addrs] : sender;
  const unique = (list: MailAddress[]) => list.filter((a, i) => a.email.toLowerCase() !== me && list.findIndex((b) => b.email.toLowerCase() === a.email.toLowerCase()) === i);
  const toList = unique(to);
  const cc = mode.kind === "replyAll" ? unique(m.cc_addrs).filter((a) => !toList.some((t) => t.email.toLowerCase() === a.email.toLowerCase())) : [];
  return {
    ...blank,
    title: "Reply",
    to: toList.map(formatAddress).join(", "),
    cc: cc.map(formatAddress).join(", "),
    subject: prefixed("Re", m.subject),
    body: sig + quoted(m),
    inReplyTo: m.id,
  };
}

function startFromDraft(m: MailMessage): Start {
  return {
    title: "Draft",
    to: m.to_addrs.map(formatAddress).join(", "),
    cc: m.cc_addrs.map(formatAddress).join(", "),
    bcc: m.bcc_addrs.map(formatAddress).join(", "),
    subject: m.subject,
    body: m.body_text.replace(/\n$/, ""), // the newline the mail format adds at the end
    draftId: m.id,
    draftFiles: m.attachments.filter((a) => !a.inline),
    inReplyTo: null,
    forwardOf: null,
    forwardFiles: [],
  };
}

/** A recipients line with suggestions for the address being typed (people you've emailed, then colleagues). */
function Recipients({ id, label, value, onChange, error, children }: { id: string; label: string; value: string; onChange: (v: string) => void; error?: string; children?: React.ReactNode }) {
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
    <div className="relative border-b">
      <div className="flex items-center gap-2 px-3">
        <label htmlFor={id} className="text-sm text-muted-foreground">{label}</label>
        <input
          id={id}
          value={value}
          autoComplete="off"
          aria-invalid={!!error || undefined}
          onFocus={() => setFocused(true)}
          onBlur={() => setTimeout(() => setFocused(false), 150)}
          onChange={(e) => onChange(e.target.value)}
          className="h-9 min-w-0 flex-1 bg-transparent text-sm outline-none"
        />
        {children}
      </div>
      {error && <p role="alert" className="px-3 pb-1 text-xs text-destructive">{error}</p>}
      {focused && !!q.data?.length && (
        <ul role="listbox" aria-label={`Suggestions for ${label}`} className="absolute inset-x-2 top-full z-10 rounded-md border bg-card p-1 text-sm shadow-lg">
          {q.data.slice(0, 6).map((a) => (
            <li key={a.email}>
              <button type="button" role="option" aria-selected={false} className="w-full rounded px-2 py-1.5 text-left hover:bg-muted" onMouseDown={(e) => e.preventDefault()} onClick={() => pick(a)}>
                {a.name ? <><span className="font-medium">{a.name}</span> <span className="text-muted-foreground">{a.email}</span></> : a.email}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const SAVE_AFTER_MS = 2500;

function Editor({ start, account, onClose }: { start: Start; account: MailAccount; onClose: () => void }) {
  const qc = useQueryClient();
  const [fields, setFields] = useState<Fields>({ to: start.to, cc: start.cc, bcc: start.bcc, subject: start.subject, body: start.body });
  const [showCc, setShowCc] = useState(!!start.cc);
  const [showBcc, setShowBcc] = useState(!!start.bcc);
  const [draftFiles, setDraftFiles] = useState<MailAttachment[]>(start.draftFiles);
  const [newFiles, setNewFiles] = useState<File[]>([]);
  const [size, setSize] = useState<"normal" | "min" | "max">("normal");
  const [status, setStatus] = useState<"idle" | "saving" | "saved" | "error">(start.draftId ? "saved" : "idle");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [sending, setSending] = useState(false);
  const [edits, setEdits] = useState(0); // bumps on every change, to (re)start the save timer
  const fileInput = useRef<HTMLInputElement>(null);

  // What the save queue reads: always the latest, whenever a save actually runs.
  const live = useRef({ fields, draftFiles, newFiles });
  live.current = { fields, draftFiles, newFiles };
  const draftId = useRef<string | null>(start.draftId);
  const dirty = useRef(false); // changed since the last save
  const busy = useRef(false); // sending or discarding: no more saves
  const chain = useRef<Promise<void>>(Promise.resolve());

  const touch = () => {
    dirty.current = true;
    setEdits((n) => n + 1);
  };
  const change = (patch: Partial<Fields>) => {
    setFields((f) => ({ ...f, ...patch }));
    touch();
  };

  const payload = useCallback(() => {
    const { fields: f, draftFiles: kept, newFiles: files } = live.current;
    const message = {
      ...f,
      in_reply_to: start.inReplyTo,
      forward_of: draftId.current ? null : start.forwardOf,
      draft_id: draftId.current,
      keep_attachments: draftId.current ? kept.map((a) => a.index) : null,
    };
    const form = new FormData();
    form.append("message", JSON.stringify(message));
    files.forEach((file) => form.append("files", file));
    return { form, files };
  }, [start.inReplyTo, start.forwardOf]);

  /** Queue a save of the latest state; saves run one after another, each replacing the one before. */
  const save = useCallback(() => {
    chain.current = chain.current.then(async () => {
      if (!dirty.current || busy.current) return;
      dirty.current = false;
      const { form, files } = payload();
      setStatus("saving");
      try {
        const saved = await api.post<MailDraft>("/mail/drafts", form);
        draftId.current = saved.id;
        setNewFiles((list) => list.filter((file) => !files.includes(file)));
        setDraftFiles(saved.attachments.filter((a) => !a.inline));
        setStatus("saved");
        qc.invalidateQueries({ queryKey: ["mail", "folders"] });
        qc.invalidateQueries({ queryKey: ["mail", "list"] });
      } catch {
        dirty.current = true;
        setStatus("error");
      }
    });
    return chain.current;
  }, [payload, qc]);

  useEffect(() => {
    if (!dirty.current) return;
    const timer = setTimeout(() => void save(), SAVE_AFTER_MS);
    return () => clearTimeout(timer);
  }, [edits, save]);

  // Replaced by another email, or the page left: what isn't saved yet is saved.
  useEffect(() => () => void save(), [save]);

  const close = () => {
    if (dirty.current) void save().then(() => toast.success("Draft saved"));
    onClose();
  };

  const discard = () => {
    busy.current = true;
    onClose();
    void chain.current.then(async () => {
      if (draftId.current) {
        await api.delete(`/mail/messages/${draftId.current}`).catch(() => {});
        qc.invalidateQueries({ queryKey: ["mail"] });
      }
      toast.success("Draft discarded");
    });
  };

  const send = async () => {
    busy.current = true;
    setSending(true);
    setErrors({});
    await chain.current; // a save on its way finishes first, so the right draft is the one removed
    try {
      await api.post("/mail/send", payload().form);
      qc.invalidateQueries({ queryKey: ["mail"] });
      toast.success("Message sent");
      onClose();
    } catch (err) {
      busy.current = false;
      setSending(false);
      if (err instanceof ApiError) setErrors(err.fieldErrors());
      toast.error(errorText(err, "Could not send"));
    }
  };

  const title = fields.subject.trim() || start.title;
  const files = [...(draftId.current ? [] : start.forwardFiles), ...draftFiles];
  const statusText = status === "saving" ? "Saving…" : status === "saved" ? "Draft saved" : status === "error" ? "Couldn't save the draft" : "";

  return (
    <div
      role="dialog"
      aria-label={title}
      className={cn(
        "fixed z-50 flex flex-col overflow-hidden border bg-card shadow-2xl",
        size === "max" && "inset-2 rounded-xl sm:inset-8",
        size === "min" && "bottom-0 right-4 w-72 rounded-t-xl",
        size === "normal" && "inset-0 sm:inset-auto sm:bottom-0 sm:right-6 sm:h-[min(38rem,88vh)] sm:w-[36rem] sm:rounded-t-xl",
      )}
    >
      <header className="flex h-10 shrink-0 items-center gap-1 bg-muted px-3">
        <button type="button" className="min-w-0 flex-1 truncate text-left text-sm font-medium" onClick={() => setSize((s) => (s === "min" ? "normal" : "min"))}>
          {title}
        </button>
        <Button type="button" variant="ghost" size="icon" className="size-7" aria-label={size === "min" ? "Restore" : "Minimise"} onClick={() => setSize((s) => (s === "min" ? "normal" : "min"))}><Minus /></Button>
        <Button type="button" variant="ghost" size="icon" className="hidden size-7 sm:inline-flex" aria-label={size === "max" ? "Exit full screen" : "Full screen"} onClick={() => setSize((s) => (s === "max" ? "normal" : "max"))}>
          {size === "max" ? <Minimize2 /> : <Maximize2 />}
        </Button>
        <Button type="button" variant="ghost" size="icon" className="size-7" aria-label="Save and close" onClick={close}><X /></Button>
      </header>
      <form
        className={cn("flex min-h-0 flex-1 flex-col", size === "min" && "hidden")}
        onSubmit={(e) => { e.preventDefault(); void send(); }}
        onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); void send(); } }}
      >
        <p className="border-b px-3 py-2 text-xs text-muted-foreground">From {account.display_name} &lt;{account.email}&gt;</p>
        <Recipients id="mail_to" label="To" value={fields.to} onChange={(to) => change({ to })} error={errors.to}>
          {!showCc && <button type="button" className="text-sm text-muted-foreground hover:text-foreground hover:underline" onClick={() => setShowCc(true)}>Cc</button>}
          {!showBcc && <button type="button" className="text-sm text-muted-foreground hover:text-foreground hover:underline" onClick={() => setShowBcc(true)}>Bcc</button>}
        </Recipients>
        {showCc && <Recipients id="mail_cc" label="Cc" value={fields.cc} onChange={(cc) => change({ cc })} error={errors.cc} />}
        {showBcc && <Recipients id="mail_bcc" label="Bcc" value={fields.bcc} onChange={(bcc) => change({ bcc })} error={errors.bcc} />}
        <input
          aria-label="Subject"
          placeholder="Subject"
          value={fields.subject}
          maxLength={998}
          onChange={(e) => change({ subject: e.target.value })}
          className="h-10 shrink-0 border-b bg-transparent px-3 text-sm outline-none"
        />
        <textarea
          aria-label="Message"
          value={fields.body}
          onChange={(e) => change({ body: e.target.value })}
          autoFocus={start.title !== "Forward"}
          className="min-h-40 flex-1 resize-none bg-transparent p-3 text-sm leading-relaxed outline-none"
        />
        {(files.length > 0 || newFiles.length > 0) && (
          <ul className="flex max-h-28 shrink-0 flex-wrap gap-2 overflow-y-auto px-3 pb-2 text-sm" aria-label="Attachments">
            {files.map((a) => (
              <li key={`d-${a.index}`} className="flex items-center gap-1.5 rounded-md border bg-muted/40 px-2 py-1">
                <Paperclip className="size-3.5 text-muted-foreground" aria-hidden />
                <span className="max-w-48 truncate">{a.filename}</span>
                <span className="text-xs text-muted-foreground">{fileSize(a.size)}</span>
                {draftId.current && (
                  <button type="button" aria-label={`Remove ${a.filename}`} onClick={() => { setDraftFiles((list) => list.filter((x) => x.index !== a.index)); touch(); }}><X className="size-3.5" /></button>
                )}
              </li>
            ))}
            {newFiles.map((f, i) => (
              <li key={`n-${f.name}-${i}`} className="flex items-center gap-1.5 rounded-md border bg-muted/40 px-2 py-1">
                <Paperclip className="size-3.5 text-muted-foreground" aria-hidden />
                <span className="max-w-48 truncate">{f.name}</span>
                <span className="text-xs text-muted-foreground">{fileSize(f.size)}</span>
                <button type="button" aria-label={`Remove ${f.name}`} onClick={() => { setNewFiles((list) => list.filter((_, j) => j !== i)); touch(); }}><X className="size-3.5" /></button>
              </li>
            ))}
          </ul>
        )}
        {errors.attachments && <p role="alert" className="px-3 pb-2 text-xs text-destructive">{errors.attachments}</p>}
        <input
          ref={fileInput}
          type="file"
          multiple
          hidden
          aria-label="Attach files"
          onChange={(e) => { const picked = Array.from(e.target.files ?? []); setNewFiles((list) => [...list, ...picked]); e.target.value = ""; touch(); }}
        />
        <footer className="flex shrink-0 items-center gap-2 border-t px-3 py-2">
          <Button type="submit" className="rounded-full px-6" loading={sending}><Send /> Send</Button>
          <Button type="button" variant="ghost" size="icon" aria-label="Attach" title="Attach files" onClick={() => fileInput.current?.click()}><Paperclip /></Button>
          <span className={cn("flex-1 truncate text-xs text-muted-foreground", status === "error" && "text-destructive")} aria-live="polite">{statusText}</span>
          <Button type="button" variant="ghost" size="icon" aria-label="Discard draft" title="Discard draft" onClick={discard}><Trash2 /></Button>
        </footer>
      </form>
    </div>
  );
}

function DraftEditor({ id, account, onClose }: { id: string; account: MailAccount; onClose: () => void }) {
  const q = useQuery({ queryKey: ["mail", "message", id], queryFn: () => api.get<MailMessage>(`/mail/messages/${id}`) });
  useEffect(() => {
    if (q.isError) {
      toast.error(errorText(q.error, "Couldn't open the draft"));
      onClose();
    }
  }, [q.isError, q.error, onClose]);
  if (!q.data) {
    return <div role="status" className="fixed bottom-0 right-6 z-50 w-72 rounded-t-xl border bg-card px-3 py-2.5 text-sm shadow-2xl">Opening draft…</div>;
  }
  return <Editor start={startFromDraft(q.data)} account={account} onClose={onClose} />;
}

/** Writing an email, in a window at the bottom right (like Gmail's): minimise it to keep reading, or go full screen.
 * It is saved to Drafts on the mail server as you write. */
export function Compose({ mode, account, onClose }: { mode: ComposeMode; account: MailAccount; onClose: () => void }) {
  if (mode.kind === "draft") return <DraftEditor id={mode.id} account={account} onClose={onClose} />;
  return <Editor start={startFrom(mode, account)} account={account} onClose={onClose} />;
}
