"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ChevronLeft, ChevronRight, Forward, Paperclip, Reply, ReplyAll, Star } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { formatAddress } from "@/components/mail/compose";
import { PAGE_SIZE, errorText, fileSize, findView, folderLabel, listQuery, mailHref, when } from "@/components/mail/folders";
import { ActionButtons, useBulk } from "@/components/mail/mail-list";
import { useMail } from "@/components/mail/mail-shell";
import { MessageBody } from "@/components/mail/message-body";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import type { MailAddress, MailMessage, MailRow, Page } from "@/lib/types";
import { cn } from "@/lib/utils";

function hue(text: string): number {
  let h = 0;
  for (const c of text) h = (h * 31 + c.charCodeAt(0)) % 360;
  return h;
}

function Avatar({ name, email }: { name: string; email: string }) {
  const letter = (name || email || "?").trim()[0]?.toUpperCase() ?? "?";
  return (
    <span aria-hidden className="flex size-10 shrink-0 items-center justify-center rounded-full text-sm font-semibold text-white" style={{ background: `oklch(0.6 0.13 ${hue(email || name)})` }}>
      {letter}
    </span>
  );
}

function longDate(iso: string): string {
  const d = new Date(iso);
  const mins = Math.round((Date.now() - d.getTime()) / 60_000);
  const ago = mins < 60 ? `${Math.max(1, mins)} min ago` : mins < 60 * 24 ? `${Math.round(mins / 60)} hours ago` : mins < 60 * 24 * 7 ? `${Math.round(mins / 60 / 24)} days ago` : "";
  return `${d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}${ago ? ` (${ago})` : ""}`;
}

function names(list: MailAddress[], me: string): string {
  return list.map((a) => (a.email.toLowerCase() === me ? "me" : a.name || a.email)).join(", ");
}

/** One email of the conversation, opened out: who, when, the content, its attachments. */
function Expanded({ m, me, onCollapse, onReply }: { m: MailMessage; me: string; onCollapse?: () => void; onReply: (kind: "reply" | "replyAll" | "forward") => void }) {
  const qc = useQueryClient();
  const [details, setDetails] = useState(false);
  const star = useMutation({
    mutationFn: () => api.post(`/mail/messages/${m.id}/flags`, { flagged: !m.flagged }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["mail"] }),
    onError: (err) => toast.error(errorText(err, "Could not star")),
  });
  const files = m.attachments.filter((a) => !a.inline);
  return (
    <article aria-label={`Email from ${m.from_name || m.from_addr}`} className="flex gap-3 py-4">
      <Avatar name={m.from_name} email={m.from_addr} />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-start gap-x-3 gap-y-1">
          <button type="button" className="min-w-0 flex-1 text-left" onClick={onCollapse} disabled={!onCollapse}>
            <span className="font-semibold">{m.from_name || m.from_addr}</span>{" "}
            {m.from_name && <span className="text-xs text-muted-foreground">&lt;{m.from_addr}&gt;</span>}
          </button>
          <time className="text-xs text-muted-foreground" dateTime={m.sent_at}>{longDate(m.sent_at)}</time>
          <div className="flex items-center">
            <Button variant="ghost" size="icon" className="size-8 rounded-full" aria-label={m.flagged ? "Starred" : "Not starred"} aria-pressed={m.flagged} onClick={() => star.mutate()}>
              <Star className={cn(m.flagged && "fill-warning text-warning")} />
            </Button>
            <Button variant="ghost" size="icon" className="size-8 rounded-full" aria-label="Reply" title="Reply" onClick={() => onReply("reply")}><Reply /></Button>
          </div>
        </div>
        <button type="button" className="text-xs text-muted-foreground hover:underline" aria-expanded={details} onClick={() => setDetails((d) => !d)}>
          to {names(m.to_addrs, me) || "(nobody)"}{m.cc_addrs.length > 0 && `, cc ${names(m.cc_addrs, me)}`} ▾
        </button>
        {details && (
          <dl className="mt-2 grid w-fit grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 rounded-md border bg-muted/30 p-2 text-xs">
            <dt className="text-muted-foreground">from:</dt><dd className="break-all">{formatAddress({ name: m.from_name, email: m.from_addr })}</dd>
            <dt className="text-muted-foreground">to:</dt><dd className="break-all">{m.to_addrs.map(formatAddress).join(", ") || "—"}</dd>
            {m.cc_addrs.length > 0 && <><dt className="text-muted-foreground">cc:</dt><dd className="break-all">{m.cc_addrs.map(formatAddress).join(", ")}</dd></>}
            {m.bcc_addrs.length > 0 && <><dt className="text-muted-foreground">bcc:</dt><dd className="break-all">{m.bcc_addrs.map(formatAddress).join(", ")}</dd></>}
            <dt className="text-muted-foreground">date:</dt><dd>{new Date(m.sent_at).toLocaleString()}</dd>
            <dt className="text-muted-foreground">subject:</dt><dd>{m.subject || "(no subject)"}</dd>
          </dl>
        )}
        <div className="mt-3"><MessageBody key={m.id} html={m.body_html} text={m.body_text} /></div>
        {files.length > 0 && (
          <div className="mt-4 border-t pt-3">
            <p className="mb-2 text-xs font-medium text-muted-foreground">{files.length === 1 ? "One attachment" : `${files.length} attachments`}</p>
            <ul className="flex flex-wrap gap-2" aria-label="Attachments">
              {files.map((a) => (
                <li key={a.index}>
                  <a href={`/api/v1/mail/messages/${m.id}/attachments/${a.index}`} download={a.filename} className="flex w-52 items-center gap-2 rounded-lg border bg-card px-3 py-2 text-sm hover:bg-muted">
                    <Paperclip className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                    <span className="min-w-0 flex-1"><span className="block truncate">{a.filename}</span><span className="text-xs text-muted-foreground">{fileSize(a.size)}</span></span>
                  </a>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </article>
  );
}

/** An email of the conversation that isn't opened out: one line; click to read it. */
function Collapsed({ row, onOpen }: { row: MailRow; onOpen: () => void }) {
  return (
    <button type="button" onClick={onOpen} className="flex w-full items-center gap-3 py-3 text-left text-sm hover:bg-muted/40">
      <Avatar name={row.from_name} email={row.from_addr} />
      <span className="min-w-0 flex-1">
        <span className={cn("block truncate", !row.seen && "font-semibold")}>{row.from_name || row.from_addr}</span>
        <span className="block truncate text-muted-foreground">{row.snippet}</span>
      </span>
      <span className="shrink-0 text-xs text-muted-foreground">{when(row.sent_at)}</span>
    </button>
  );
}

function LazyExpanded({ id, me, onCollapse, onReply }: { id: string; me: string; onCollapse: () => void; onReply: (m: MailMessage, kind: "reply" | "replyAll" | "forward") => void }) {
  const q = useQuery({ queryKey: ["mail", "message", id], queryFn: () => api.get<MailMessage>(`/mail/messages/${id}`) });
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!q.data) return <TableSkeleton rows={2} />;
  return <Expanded m={q.data} me={me} onCollapse={onCollapse} onReply={(k) => onReply(q.data!, k)} />;
}

export function MailThread({ slug, id }: { slug: string; id: string }) {
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const { folders, account, compose } = useMail();
  const q = params.get("q") ?? "";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const view = findView(slug, folders, q);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const back = mailHref(slug, { page, q });

  const message = useQuery({
    queryKey: ["mail", "message", id],
    queryFn: async () => {
      const m = await api.get<MailMessage>(`/mail/messages/${id}`);
      qc.invalidateQueries({ queryKey: ["mail", "folders"] }); // opening it marked it read
      qc.invalidateQueries({ queryKey: ["mail", "list"] });
      return m;
    },
  });
  // The list it was opened from, for "3 of 50" and the newer / older arrows.
  const lq = view ? listQuery(view, page) : null;
  const list = useQuery({
    queryKey: lq?.queryKey ?? ["mail", "list", "none"],
    queryFn: () => api.get<Page<MailRow>>("/mail/messages", lq!.params),
    enabled: !!lq && (view?.kind !== "search" || !!q),
  });
  const bulk = useBulk();

  if (!view) return <ErrorState error={new Error("There's no such folder in your mailbox.")} />;
  if (message.isError) return <ErrorState error={message.error} onRetry={() => message.refetch()} />;
  const m = message.data;
  const rows = list.data?.items ?? [];
  const at = rows.findIndex((r) => r.id === id);
  const newer = at > 0 ? rows[at - 1] : undefined;
  const older = at >= 0 && at < rows.length - 1 ? rows[at + 1] : undefined;
  const me = account.email.toLowerCase();
  const reply = (target: MailMessage, kind: "reply" | "replyAll" | "forward") => compose({ kind, message: target });
  const asRow: MailRow | undefined = m && { ...m };
  const folder = m ? folders.find((f) => f.id === m.folder_id) : undefined;

  // The conversation, oldest first: the email you opened is open; click any other to read it too.
  const conversation = m ? [...m.thread, m].sort((a, b) => a.sent_at.localeCompare(b.sent_at)) : [];

  return (
    <section aria-label="Conversation" className="overflow-hidden rounded-2xl border bg-card">
      <div className="flex min-h-12 flex-wrap items-center gap-1 border-b px-2 py-1">
        <Button variant="ghost" size="icon" className="rounded-full" aria-label={`Back to ${view.label}`} title={`Back to ${view.label}`} asChild>
          <Link href={back}><ArrowLeft /></Link>
        </Button>
        {asRow && <ActionButtons view={folder ? { kind: "folder", slug, label: folderLabel(folder), icon: view.icon, folder } : view} rows={[asRow]} folders={folders} bulk={bulk} onMoved={() => router.push(back)} />}
        {at >= 0 && (
          <div className="ml-auto flex items-center gap-1 text-xs text-muted-foreground">
            <span className="tabular-nums">{(page - 1) * PAGE_SIZE + at + 1} of {(list.data?.total ?? 0).toLocaleString()}</span>
            <Button variant="ghost" size="icon" className="size-8 rounded-full" aria-label="Newer" disabled={!newer} onClick={() => newer && router.push(mailHref(slug, { id: newer.id, page, q }))}><ChevronLeft /></Button>
            <Button variant="ghost" size="icon" className="size-8 rounded-full" aria-label="Older" disabled={!older} onClick={() => older && router.push(mailHref(slug, { id: older.id, page, q }))}><ChevronRight /></Button>
          </div>
        )}
      </div>
      {!m ? (
        <div className="p-4"><TableSkeleton rows={4} /></div>
      ) : (
        <div className="px-4 pb-6 sm:px-6">
          <div className="flex flex-wrap items-center gap-2 pt-5">
            <h2 className="text-xl break-words sm:text-2xl">{m.subject || "(no subject)"}</h2>
            {folder && <span className="rounded bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">{folderLabel(folder)}</span>}
          </div>
          <div className="divide-y">
            {conversation.map((t) =>
              t.id === m.id ? (
                <Expanded key={t.id} m={m} me={me} onReply={(k) => reply(m, k)} />
              ) : open.has(t.id) ? (
                <LazyExpanded key={t.id} id={t.id} me={me} onCollapse={() => setOpen((s) => { const n = new Set(s); n.delete(t.id); return n; })} onReply={reply} />
              ) : (
                <Collapsed key={t.id} row={t} onOpen={() => setOpen((s) => new Set(s).add(t.id))} />
              ),
            )}
          </div>
          {folder?.role !== "drafts" && (
            <div className="flex flex-wrap gap-2 pl-[3.25rem] pt-2">
              <Button variant="outline" className="rounded-full" onClick={() => reply(m, "reply")}><Reply /> Reply</Button>
              {m.to_addrs.length + m.cc_addrs.length > 1 && <Button variant="outline" className="rounded-full" onClick={() => reply(m, "replyAll")}><ReplyAll /> Reply all</Button>}
              <Button variant="outline" className="rounded-full" onClick={() => reply(m, "forward")}><Forward /> Forward</Button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
