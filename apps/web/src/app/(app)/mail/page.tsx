"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  ArrowLeft,
  FileText,
  Folder,
  Forward,
  Inbox,
  Lock,
  Mail,
  MailOpen,
  Paperclip,
  PenSquare,
  RefreshCw,
  Reply,
  ReplyAll,
  Search,
  Send,
  Settings,
  ShieldAlert,
  Star,
  Trash2,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { FormField } from "@/components/erp/form-field";
import { PageHeader } from "@/components/erp/page-header";
import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { Compose, type ComposeMode, formatAddress } from "@/components/mail/compose";
import { MessageBody } from "@/components/mail/message-body";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input, Select, Textarea } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import { useMe } from "@/lib/session";
import type { MailAccount, Mailbox, MailFolder, MailMessage, MailRow, Page } from "@/lib/types";
import { cn } from "@/lib/utils";

const ROLE_ICON: Record<string, LucideIcon> = { inbox: Inbox, sent: Send, drafts: FileText, archive: Archive, junk: ShieldAlert, trash: Trash2 };
const PAGE_SIZE = 50;

function errorText(err: unknown, fallback: string) {
  return err instanceof ApiError ? [err.message, ...err.errors.map((e) => e.message)].join(" · ") : fallback;
}

function when(iso: string): string {
  const d = new Date(iso);
  const now = new Date();
  if (d.toDateString() === now.toDateString()) return d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  return d.toLocaleDateString(undefined, d.getFullYear() === now.getFullYear() ? { day: "numeric", month: "short" } : { day: "numeric", month: "short", year: "numeric" });
}

function size(bytes: number): string {
  return bytes < 1024 ? `${bytes} B` : bytes < 1024 * 1024 ? `${Math.round(bytes / 1024)} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

// ---- connecting -----------------------------------------------------------------------------------

function ConnectForm({ mailbox, onDone }: { mailbox: Mailbox; onDone?: () => void }) {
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

function MailSettings({ mailbox, onClose }: { mailbox: Mailbox; onClose: () => void }) {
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

// ---- reading ---------------------------------------------------------------------------------------

function Reader({ id, folders, onCompose, onOpen, onClosed }: { id: string; folders: MailFolder[]; onCompose: (m: ComposeMode) => void; onOpen: (id: string) => void; onClosed: () => void }) {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["mail", "message", id],
    queryFn: async () => {
      const m = await api.get<MailMessage>(`/mail/messages/${id}`);
      qc.invalidateQueries({ queryKey: ["mail", "folders"] });
      qc.invalidateQueries({ queryKey: ["mail", "list"] });
      return m;
    },
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["mail"] });
  const flags = useMutation({
    mutationFn: (body: { seen?: boolean; flagged?: boolean }) => api.post(`/mail/messages/${id}/flags`, body),
    onSuccess: (_, body) => { refresh(); if (body.seen === false) onClosed(); },
    onError: (err) => toast.error(errorText(err, "Could not update")),
  });
  const move = useMutation({
    mutationFn: (folderId: string) => api.post<MailFolder>(`/mail/messages/${id}/move`, { folder_id: folderId }),
    onSuccess: (f) => { toast.success(`Moved to ${f.name}`); onClosed(); refresh(); },
    onError: (err) => toast.error(errorText(err, "Could not move")),
  });
  const remove = useMutation({
    mutationFn: () => api.delete<{ result: string }>(`/mail/messages/${id}`),
    onSuccess: (r) => { toast.success(r.result === "trash" ? "Moved to Trash" : "Deleted"); onClosed(); refresh(); },
    onError: (err) => toast.error(errorText(err, "Could not delete")),
  });
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const m = q.data;
  if (!m) return <TableSkeleton rows={4} />;
  const archive = folders.find((f) => f.role === "archive");
  const files = m.attachments.filter((a) => !a.inline);
  return (
    <article className="flex min-w-0 flex-col gap-4" aria-label="Email">
      <div className="flex flex-wrap items-center gap-1">
        <Button variant="ghost" size="sm" className="lg:hidden" onClick={onClosed}><ArrowLeft /> Back</Button>
        <Button variant="outline" size="sm" onClick={() => onCompose({ kind: "reply", message: m })}><Reply /> Reply</Button>
        <Button variant="outline" size="sm" onClick={() => onCompose({ kind: "replyAll", message: m })}><ReplyAll /> Reply all</Button>
        <Button variant="outline" size="sm" onClick={() => onCompose({ kind: "forward", message: m })}><Forward /> Forward</Button>
        <span className="mx-1 h-5 w-px bg-border" aria-hidden />
        {archive && m.folder_role !== "archive" && (
          <Button variant="ghost" size="sm" loading={move.isPending} onClick={() => move.mutate(archive.id)}><Archive /> Archive</Button>
        )}
        <Button variant="ghost" size="sm" loading={remove.isPending} onClick={() => remove.mutate()}><Trash2 /> {m.folder_role === "trash" ? "Delete forever" : "Delete"}</Button>
        <Button variant="ghost" size="sm" onClick={() => flags.mutate({ seen: false })}><Mail /> Mark unread</Button>
        <Button variant="ghost" size="sm" aria-pressed={m.flagged} onClick={() => flags.mutate({ flagged: !m.flagged })}>
          <Star className={cn(m.flagged && "fill-warning text-warning")} /> {m.flagged ? "Unflag" : "Flag"}
        </Button>
        <Select aria-label="Move to folder" className="h-8 w-auto text-xs" value="" onChange={(e) => e.target.value && move.mutate(e.target.value)}>
          <option value="">Move to…</option>
          {folders.filter((f) => f.id !== m.folder_id).map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
        </Select>
      </div>
      <div>
        <h2 className="text-xl font-semibold break-words">{m.subject || "(no subject)"}</h2>
        <div className="mt-2 flex flex-wrap items-baseline justify-between gap-2 text-sm">
          <p><span className="font-medium">{m.from_name || m.from_addr}</span> {m.from_name && <span className="text-muted-foreground">&lt;{m.from_addr}&gt;</span>}</p>
          <time className="text-muted-foreground" dateTime={m.sent_at}>{new Date(m.sent_at).toLocaleString()}</time>
        </div>
        <p className="text-xs text-muted-foreground break-words">To: {m.to_addrs.map(formatAddress).join(", ") || "—"}</p>
        {m.cc_addrs.length > 0 && <p className="text-xs text-muted-foreground break-words">Cc: {m.cc_addrs.map(formatAddress).join(", ")}</p>}
      </div>
      {files.length > 0 && (
        <ul className="flex flex-wrap gap-2" aria-label="Attachments">
          {files.map((a) => (
            <li key={a.index}>
              <a href={`/api/v1/mail/messages/${m.id}/attachments/${a.index}`} download={a.filename} className="flex items-center gap-1.5 rounded-md border bg-card px-2.5 py-1.5 text-sm hover:bg-muted">
                <Paperclip className="size-3.5" aria-hidden /> {a.filename} <span className="text-xs text-muted-foreground">{size(a.size)}</span>
              </a>
            </li>
          ))}
        </ul>
      )}
      <MessageBody key={m.id} html={m.body_html} text={m.body_text} />
      {m.thread.length > 0 && (
        <div className="text-sm">
          <p className="mb-1 font-medium">In this conversation</p>
          <ul className="flex flex-col divide-y rounded-md border">
            {m.thread.map((t) => (
              <li key={t.id}>
                <button type="button" onClick={() => onOpen(t.id)} className="flex w-full justify-between gap-3 px-3 py-2 text-left hover:bg-muted">
                  <span className="truncate"><span className="font-medium">{t.from_name || t.from_addr}</span> · {t.subject}</span>
                  <span className="shrink-0 text-muted-foreground">{when(t.sent_at)}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </article>
  );
}

// ---- the mailbox -----------------------------------------------------------------------------------

function MailboxView({ mailbox }: { mailbox: Mailbox }) {
  const qc = useQueryClient();
  const account = mailbox.account!;
  const [folderId, setFolderId] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);
  const [compose, setCompose] = useState<ComposeMode | null>(null);
  const [settings, setSettings] = useState(false);
  const folders = useQuery({ queryKey: ["mail", "folders"], queryFn: () => api.get<MailFolder[]>("/mail/folders"), refetchInterval: 60_000 });
  // A mailbox connected at sign-in is copied the first time Mail is opened (the worker would within 2 minutes).
  const firstCopy = account.status === "syncing" && !account.last_synced_at;
  useEffect(() => {
    if (firstCopy) api.post("/mail/sync").then(() => qc.invalidateQueries({ queryKey: ["mail"] })).catch(() => {});
  }, [firstCopy, qc]);
  // Each time the mailbox finishes updating (the first copy, the worker, Refresh), show what it brought.
  useEffect(() => {
    if (account.last_synced_at) {
      qc.invalidateQueries({ queryKey: ["mail", "folders"] });
      qc.invalidateQueries({ queryKey: ["mail", "list"] });
    }
  }, [account.last_synced_at, qc]);
  const inbox = folders.data?.find((f) => f.role === "inbox");
  const current = q ? null : folderId ?? inbox?.id ?? null;
  const list = useInfiniteQuery({
    queryKey: ["mail", "list", current, q],
    queryFn: ({ pageParam }) => api.get<Page<MailRow>>("/mail/messages", { folder_id: current, q: q || undefined, page: pageParam, page_size: PAGE_SIZE }),
    initialPageParam: 1,
    getNextPageParam: (last) => (last.page * last.page_size < last.total ? last.page + 1 : undefined),
    enabled: !!folders.data,
    refetchInterval: 60_000,
  });
  const sync = useMutation({
    mutationFn: () => api.post<MailAccount>("/mail/sync"),
    onSuccess: (a) => {
      qc.invalidateQueries({ queryKey: ["mail"] });
      if (a.status === "error") toast.error(a.last_error ?? "Sync failed");
    },
    onError: (err) => toast.error(errorText(err, "Could not refresh")),
  });
  const rows = list.data?.pages.flatMap((p) => p.items) ?? [];
  const total = list.data?.pages[0]?.total ?? 0;
  const folderName = q ? `Search: “${q}”` : folders.data?.find((f) => f.id === current)?.name ?? "Inbox";

  return (
    <>
      <PageHeader
        title="Mail"
        description={<>{account.display_name} &lt;{account.email}&gt;{account.last_synced_at && <> · updated {when(account.last_synced_at)}</>}</>}
        actions={
          <>
            <Button onClick={() => setCompose({ kind: "new" })}><PenSquare /> New email</Button>
            <Button variant="outline" loading={sync.isPending} onClick={() => sync.mutate()}><RefreshCw /> Refresh</Button>
            <Button variant="outline" size="icon" aria-label="Mail settings" onClick={() => setSettings(true)}><Settings /></Button>
          </>
        }
      />
      {account.status === "error" && (
        <div role="alert" className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm">
          <span>Your mailbox couldn&apos;t be updated: {account.last_error}</span>
          <Button size="sm" variant="outline" onClick={() => setSettings(true)}>Fix it</Button>
        </div>
      )}
      {account.status === "syncing" && <p className="mb-4 text-sm text-muted-foreground">Copying your mailbox… this takes a minute the first time.</p>}
      <div className="grid gap-4 lg:grid-cols-[12rem_minmax(18rem,24rem)_1fr]">
        <nav aria-label="Folders" className={cn("flex flex-col gap-3", openId && "hidden lg:flex")}>
          <form role="search" className="relative" onSubmit={(e) => { e.preventDefault(); setQ(search.trim()); setOpenId(null); }}>
            <Search className="absolute left-2.5 top-2.5 size-4 text-muted-foreground" aria-hidden />
            <Input aria-label="Search mail" placeholder="Search mail" className="pl-8" value={search} onChange={(e) => { setSearch(e.target.value); if (!e.target.value) setQ(""); }} />
          </form>
          <ul className="flex gap-1 overflow-x-auto lg:flex-col">
            {folders.data?.map((f) => {
              const Icon = ROLE_ICON[f.role ?? ""] ?? Folder;
              const active = !q && f.id === current;
              return (
                <li key={f.id}>
                  <button
                    type="button"
                    aria-current={active ? "page" : undefined}
                    onClick={() => { setFolderId(f.id); setQ(""); setSearch(""); setOpenId(null); }}
                    className={cn("flex w-full items-center gap-2 whitespace-nowrap rounded-md px-2.5 py-1.5 text-sm", active ? "bg-primary/10 font-medium text-primary" : "hover:bg-muted")}
                  >
                    <Icon className="size-4" aria-hidden />
                    <span className="flex-1 truncate text-left">{f.name}</span>
                    {f.unread > 0 && f.role !== "sent" && f.role !== "trash" && <Badge variant="default" className="tabular">{f.unread}</Badge>}
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>

        <section aria-label={folderName} className={cn("min-w-0", openId && "hidden lg:block")}>
          <Card className="overflow-hidden">
            <div className="flex items-center justify-between border-b px-3 py-2 text-sm">
              <span className="font-medium">{folderName}</span>
              <span className="text-muted-foreground tabular">{total}</span>
            </div>
            {list.isError ? <div className="p-3"><ErrorState error={list.error} onRetry={() => list.refetch()} /></div> : !list.data ? <div className="p-3"><TableSkeleton rows={6} /></div> : rows.length === 0 ? (
              <p className="p-6 text-center text-sm text-muted-foreground">{q ? "Nothing found." : "No emails here."}</p>
            ) : (
              <ul className="max-h-[70vh] divide-y overflow-y-auto">
                {rows.map((r) => (
                  <li key={r.id}>
                    <button
                      type="button"
                      onClick={() => setOpenId(r.id)}
                      aria-current={openId === r.id ? "true" : undefined}
                      className={cn("flex w-full flex-col gap-0.5 px-3 py-2.5 text-left text-sm hover:bg-muted", openId === r.id && "bg-primary/5", !r.seen && "bg-accent/30")}
                    >
                      <span className="flex items-center gap-2">
                        {!r.seen && <span className="size-2 shrink-0 rounded-full bg-primary" aria-label="Unread" />}
                        <span className={cn("flex-1 truncate", !r.seen && "font-semibold")}>
                          {current && folders.data?.find((f) => f.id === current)?.role === "sent" ? `To: ${r.to_addrs.map((a) => a.name || a.email).join(", ")}` : r.from_name || r.from_addr}
                        </span>
                        {r.flagged && <Star className="size-3.5 shrink-0 fill-warning text-warning" aria-label="Flagged" />}
                        {r.has_attachments && <Paperclip className="size-3.5 shrink-0 text-muted-foreground" aria-label="Has attachments" />}
                        <span className="shrink-0 text-xs text-muted-foreground">{when(r.sent_at)}</span>
                      </span>
                      <span className={cn("truncate", !r.seen ? "font-medium" : "text-foreground/90")}>{r.subject || "(no subject)"}</span>
                      <span className="truncate text-xs text-muted-foreground">{r.snippet}</span>
                    </button>
                  </li>
                ))}
                {list.hasNextPage && (
                  <li className="p-2 text-center">
                    <Button variant="ghost" size="sm" loading={list.isFetchingNextPage} onClick={() => list.fetchNextPage()}>Load more</Button>
                  </li>
                )}
              </ul>
            )}
          </Card>
        </section>

        <section aria-label="Reading" className={cn("min-w-0", !openId && "hidden lg:block")}>
          {openId && folders.data ? (
            <Card><CardContent className="pt-4">
              <Reader key={openId} id={openId} folders={folders.data} onCompose={setCompose} onOpen={setOpenId} onClosed={() => setOpenId(null)} />
            </CardContent></Card>
          ) : (
            <div className="hidden h-full min-h-64 items-center justify-center rounded-lg border border-dashed text-sm text-muted-foreground lg:flex">
              <MailOpen className="mr-2 size-4" aria-hidden /> Choose an email to read it
            </div>
          )}
        </section>
      </div>
      {compose && <Compose mode={compose} account={account} onClose={() => setCompose(null)} />}
      {settings && <MailSettings mailbox={mailbox} onClose={() => setSettings(false)} />}
    </>
  );
}

export default function MailPage() {
  const me = useMe();
  const q = useQuery({ queryKey: ["mail", "account"], queryFn: () => api.get<Mailbox>("/mail/account"), refetchInterval: (query) => (query.state.data?.account?.status === "syncing" ? 3000 : 60_000) });
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!q.data) return <TableSkeleton />;
  if (!q.data.account) {
    return (
      <>
        <PageHeader title="Mail" description="Your company mailbox, inside the ERP." />
        <Card className="max-w-xl">
          <CardHeader>
            <CardTitle>Connect your mailbox</CardTitle>
            <CardDescription>
              {me.password_from_mailbox
                ? "Your mailbox connects by itself when you sign in to the ERP with your mailbox password. Sign out and in again, or connect it here."
                : "Use your @chonryong.com address and its mailbox password. Your email stays on the mail server; the ERP keeps a copy to show and search it."}
            </CardDescription>
          </CardHeader>
          <CardContent><ConnectForm mailbox={q.data} /></CardContent>
        </Card>
      </>
    );
  }
  return <MailboxView mailbox={q.data} />;
}
