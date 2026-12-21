"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  FolderInput,
  Inbox,
  Mail,
  MailOpen,
  MoreVertical,
  Paperclip,
  ShieldAlert,
  ShieldCheck,
  Star,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { ErrorState } from "@/components/erp/states";
import { PAGE_SIZE, errorText, findView, folderLabel, listQuery, mailHref, when, type MailView } from "@/components/mail/folders";
import { useMail } from "@/components/mail/mail-shell";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/misc";
import { api } from "@/lib/api";
import type { MailBulk, MailFolder, MailRow, Page } from "@/lib/types";
import { cn } from "@/lib/utils";

export type BulkAction = "read" | "unread" | "star" | "unstar" | "move" | "archive" | "spam" | "not_spam" | "trash";

/** Acting on emails, with Gmail-like messages ("3 conversations moved to Archive."). */
export function useBulk(onDone?: () => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { ids: string[]; action: BulkAction; folder_id?: string }) => api.post<MailBulk>("/mail/messages/bulk", v),
    onSuccess: (r, v) => {
      const what = r.count === 1 ? "Conversation" : `${r.count} conversations`;
      if (r.deleted) toast.success(r.deleted === 1 ? "Conversation deleted forever." : `${r.deleted} conversations deleted forever.`);
      else if (r.moved_to) toast.success(v.action === "trash" ? `${what} moved to Trash.` : v.action === "spam" ? `${what} marked as spam.` : `${what} moved to ${r.moved_to}.`);
      else if (v.action === "read" || v.action === "unread") toast.success(`${what} marked as ${v.action}.`);
      // An open email isn't fetched again here: opening it marks it read, which would undo "Mark as unread".
      qc.invalidateQueries({ queryKey: ["mail"], predicate: (q) => q.queryKey[1] !== "message" });
      qc.invalidateQueries({ queryKey: ["mail", "message"], refetchType: "none" });
      onDone?.();
    },
    onError: (err) => toast.error(errorText(err, "That didn't work")),
  });
}

/** Who to show in a row: the sender, or in Sent and Drafts, who it's to. */
function who(r: MailRow, role: string | null | undefined): string {
  if (role === "sent" || role === "drafts") {
    const names = r.to_addrs.map((a) => a.name || a.email).join(", ");
    return names ? `To: ${names}` : "(no recipients)";
  }
  return r.from_name || r.from_addr || "(unknown sender)";
}

function MoveMenu({ folders, exclude, onPick, children }: { folders: MailFolder[]; exclude?: string; onPick: (f: MailFolder) => void; children: React.ReactNode }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{children}</DropdownMenuTrigger>
      <DropdownMenuContent align="start">
        <DropdownMenuLabel>Move to</DropdownMenuLabel>
        <DropdownMenuSeparator />
        {folders.filter((f) => f.id !== exclude && f.role !== "drafts" && f.role !== "sent").map((f) => (
          <DropdownMenuItem key={f.id} onSelect={() => onPick(f)}>{folderLabel(f)}</DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** The actions on the selected emails (and on an open one): what fits the folder they're in. */
/** `onMoved`: they've left this view (moved, deleted, or marked unread from the open email). */
export function ActionButtons({ view, rows, folders, bulk, onMoved }: { view: MailView; rows: MailRow[]; folders: MailFolder[]; bulk: ReturnType<typeof useBulk>; onMoved?: () => void }) {
  const ids = rows.map((r) => r.id);
  const role = view.kind === "folder" ? view.folder.role : null;
  const run = (action: BulkAction, folder_id?: string) => bulk.mutate({ ids, action, folder_id }, { onSuccess: () => { if (!["read", "star", "unstar"].includes(action)) onMoved?.(); } });
  const anyUnread = rows.some((r) => !r.seen);
  const allStarred = rows.every((r) => r.flagged);
  const icon = "rounded-full";
  return (
    <>
      {role !== "archive" && role !== "drafts" && folders.some((f) => f.role === "archive") && (
        <Button variant="ghost" size="icon" className={icon} aria-label="Archive" title="Archive" onClick={() => run("archive")}><Archive /></Button>
      )}
      {role === "junk" ? (
        <Button variant="ghost" size="icon" className={icon} aria-label="Not spam" title="Not spam" onClick={() => run("not_spam")}><ShieldCheck /></Button>
      ) : role !== "drafts" && role !== "sent" && folders.some((f) => f.role === "junk") ? (
        <Button variant="ghost" size="icon" className={icon} aria-label="Report spam" title="Report spam" onClick={() => run("spam")}><ShieldAlert /></Button>
      ) : null}
      <Button variant="ghost" size="icon" className={icon} aria-label={role === "trash" ? "Delete forever" : "Delete"} title={role === "trash" ? "Delete forever" : role === "drafts" ? "Discard drafts" : "Delete"} onClick={() => run("trash")}><Trash2 /></Button>
      <span className="mx-1 h-5 w-px bg-border" aria-hidden />
      <Button variant="ghost" size="icon" className={icon} aria-label={anyUnread ? "Mark as read" : "Mark as unread"} title={anyUnread ? "Mark as read" : "Mark as unread"} onClick={() => run(anyUnread ? "read" : "unread")}>
        {anyUnread ? <MailOpen /> : <Mail />}
      </Button>
      {role !== "drafts" && (
        <MoveMenu folders={folders} exclude={view.kind === "folder" ? view.folder.id : undefined} onPick={(f) => run("move", f.id)}>
          <Button variant="ghost" size="icon" className={icon} aria-label="Move to" title="Move to"><FolderInput /></Button>
        </MoveMenu>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon" className={icon} aria-label="More" title="More"><MoreVertical /></Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          <DropdownMenuItem onSelect={() => run(anyUnread ? "unread" : "read")}>{anyUnread ? "Mark as unread" : "Mark as read"}</DropdownMenuItem>
          <DropdownMenuItem onSelect={() => run(allStarred ? "unstar" : "star")}>{allStarred ? "Remove star" : "Add star"}</DropdownMenuItem>
          {role === "inbox" ? null : folders.some((f) => f.role === "inbox") && role !== "drafts" && role !== "sent" && (
            <DropdownMenuItem onSelect={() => run("move", folders.find((f) => f.role === "inbox")!.id)}><Inbox /> Move to Inbox</DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </>
  );
}

function Pager({ page, total, onPage }: { page: number; total: number; onPage: (p: number) => void }) {
  if (!total) return null;
  const first = (page - 1) * PAGE_SIZE + 1;
  const last = Math.min(total, page * PAGE_SIZE);
  return (
    <div className="ml-auto flex items-center gap-1 text-xs text-muted-foreground">
      <span className="tabular-nums">{first}–{last} of {total.toLocaleString()}</span>
      <Button variant="ghost" size="icon" className="size-8 rounded-full" aria-label="Newer" disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft /></Button>
      <Button variant="ghost" size="icon" className="size-8 rounded-full" aria-label="Older" disabled={last >= total} onClick={() => onPage(page + 1)}><ChevronRight /></Button>
    </div>
  );
}

const EMPTY: Record<string, string> = {
  inbox: "Your inbox is empty.",
  starred: "No starred messages. Stars let you give emails a special status to make them easier to find. To star an email, click the star next to it.",
  sent: "No sent messages! Send one now?",
  drafts: "You don't have any saved drafts. Saving a draft allows you to keep a message you aren't ready to send yet.",
  junk: "Hooray, no spam here!",
  trash: "No conversations in Trash.",
  archive: "Nothing archived yet.",
};

export function MailList({ slug }: { slug: string }) {
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const { folders, compose } = useMail();
  const q = params.get("q") ?? "";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const view = findView(slug, folders, q);
  const [selected, setSelected] = useState<Set<string>>(new Set());

  const lq = view ? listQuery(view, page) : null;
  const list = useQuery({
    queryKey: lq?.queryKey ?? ["mail", "list", "none"],
    queryFn: () => api.get<Page<MailRow>>("/mail/messages", lq!.params),
    enabled: !!lq && (view?.kind !== "search" || !!q),
    // Paging keeps the last page on screen until the next one loads; another folder or search doesn't, or its
    // emails would show (and could be selected and acted on) under the new folder's name.
    placeholderData: (previous, previousQuery) =>
      previousQuery && lq && previousQuery.queryKey[2] === lq.queryKey[2] && previousQuery.queryKey[3] === lq.queryKey[3] ? previous : undefined,
    refetchInterval: 60_000,
  });
  const rows = useMemo(() => list.data?.items ?? [], [list.data]);
  const total = list.data?.total ?? 0;
  useEffect(() => setSelected(new Set()), [slug, q, page]);
  // What was selected and has gone (moved, deleted) stops being selected.
  useEffect(() => setSelected((s) => new Set([...s].filter((id) => rows.some((r) => r.id === id)))), [rows]);

  const bulk = useBulk(() => setSelected(new Set()));
  const star = useMutation({
    mutationFn: (r: MailRow) => api.post<MailRow>(`/mail/messages/${r.id}/flags`, { flagged: !r.flagged }),
    onMutate: (r) => {
      if (lq) qc.setQueryData<Page<MailRow>>(lq.queryKey, (old) => old && { ...old, items: old.items.map((x) => (x.id === r.id ? { ...x, flagged: !r.flagged } : x)) });
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ["mail", "list"] }),
    onError: (err) => toast.error(errorText(err, "Could not star")),
  });

  if (!view) return <ErrorState error={new Error("There's no such folder in your mailbox.")} />;
  const role = view.kind === "folder" ? view.folder.role : view.kind === "starred" ? "starred" : null;
  const chosen = rows.filter((r) => selected.has(r.id));
  const allChosen = rows.length > 0 && chosen.length === rows.length;
  const pick = (which: "all" | "none" | "read" | "unread" | "starred" | "unstarred") => {
    const match = (r: MailRow) => ({ all: true, none: false, read: r.seen, unread: !r.seen, starred: r.flagged, unstarred: !r.flagged })[which];
    setSelected(new Set(rows.filter(match).map((r) => r.id)));
  };
  const toPage = (p: number) => router.push(mailHref(slug, { page: p, q }));
  const folderOf = (r: MailRow) => folders.find((f) => f.id === r.folder_id);

  return (
    <section aria-label={view.label} className="overflow-hidden rounded-2xl border bg-card">
      <div className="flex min-h-12 flex-wrap items-center gap-1 border-b px-2 py-1">
        <div className="flex items-center rounded-md hover:bg-muted">
          <input
            type="checkbox"
            aria-label="Select all"
            className="m-2 size-4 accent-primary"
            checked={allChosen}
            disabled={list.isPlaceholderData}
            ref={(el) => { if (el) el.indeterminate = chosen.length > 0 && !allChosen; }}
            onChange={() => pick(allChosen || chosen.length ? "none" : "all")}
          />
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button type="button" aria-label="Select" className="pr-1 text-muted-foreground"><ChevronDown className="size-3.5" /></button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              {(["all", "none", "read", "unread", "starred", "unstarred"] as const).map((w) => (
                <DropdownMenuItem key={w} onSelect={() => pick(w)}>{w[0]!.toUpperCase() + w.slice(1)}</DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
        {chosen.length > 0 ? (
          <>
            <ActionButtons view={view} rows={chosen} folders={folders} bulk={bulk} />
            <span className="ml-1 text-xs text-muted-foreground">{chosen.length} selected</span>
          </>
        ) : (
          <h2 className="ml-2 flex items-center gap-2 text-sm font-medium"><view.icon className="size-4 text-muted-foreground" aria-hidden /> {view.label}</h2>
        )}
        <Pager page={page} total={total} onPage={toPage} />
      </div>

      {list.isError ? (
        <div className="p-4"><ErrorState error={list.error} onRetry={() => list.refetch()} /></div>
      ) : view.kind === "search" && !q ? (
        <p className="p-10 text-center text-sm text-muted-foreground">Type what you&apos;re looking for in the search box.</p>
      ) : !list.data ? (
        <div className="flex flex-col gap-2 p-3">{Array.from({ length: 8 }, (_, i) => <Skeleton key={i} className="h-8 w-full" />)}</div>
      ) : rows.length === 0 ? (
        <p className="mx-auto max-w-md p-10 text-center text-sm text-muted-foreground">{view.kind === "search" ? `No messages matched your search for “${q}”.` : EMPTY[role ?? ""] ?? "No conversations here."}</p>
      ) : (
        <ul aria-label="Emails" className={cn(list.isPlaceholderData && "opacity-60")}>
          {rows.map((r) => {
            const isDraft = folderOf(r)?.role === "drafts";
            const rowRole = folderOf(r)?.role;
            const isChosen = selected.has(r.id);
            const label = `${who(r, rowRole)}, ${r.subject || "(no subject)"}${r.snippet ? `, ${r.snippet}` : ""}`;
            const chip = view.kind !== "folder" && folderOf(r) && folderOf(r)!.role !== "inbox" ? folderLabel(folderOf(r)!) : null;
            const content = (
              <>
                <span className="flex items-center gap-2 sm:w-52 sm:shrink-0">
                  <span className={cn("min-w-0 flex-1 truncate", !r.seen && "font-semibold")}>
                    {isDraft ? <><span className="text-destructive">Draft</span>{r.to_addrs.length > 0 && <span className="text-muted-foreground">, {r.to_addrs.map((a) => a.name || a.email).join(", ")}</span>}</> : who(r, rowRole)}
                  </span>
                  <span className={cn("shrink-0 text-xs sm:hidden", r.seen ? "text-muted-foreground" : "font-semibold")}>{when(r.sent_at)}</span>
                </span>
                <span className="flex min-w-0 flex-1 items-center gap-2">
                  {chip && <span className="shrink-0 rounded bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground">{chip}</span>}
                  <span className="min-w-0 truncate">
                    <span className={cn(!r.seen && "font-semibold")}>{r.subject || "(no subject)"}</span>
                    {r.snippet && <span className="text-muted-foreground"> — {r.snippet}</span>}
                  </span>
                  {r.has_attachments && <Paperclip className="size-3.5 shrink-0 text-muted-foreground" aria-label="Has attachments" />}
                </span>
                <span className={cn("hidden w-16 shrink-0 text-right text-xs sm:block sm:group-hover:hidden", r.seen ? "text-muted-foreground" : "font-semibold")}>{when(r.sent_at)}</span>
              </>
            );
            const linkClass = "flex min-w-0 flex-1 flex-col gap-0.5 py-2 text-left sm:flex-row sm:items-center sm:gap-3";
            return (
              <li
                key={r.id}
                className={cn(
                  "group relative flex items-center gap-0.5 border-b px-1 text-sm transition-shadow last:border-b-0 hover:z-10 hover:shadow-[0_1px_3px_rgb(0_0_0/0.18)]",
                  r.seen ? "bg-muted/35" : "bg-card",
                  isChosen && "bg-primary/10",
                )}
              >
                <input type="checkbox" aria-label={`Select ${r.subject || "(no subject)"}`} className="m-2 size-4 shrink-0 accent-primary" checked={isChosen} onChange={() => setSelected((s) => { const n = new Set(s); if (n.has(r.id)) n.delete(r.id); else n.add(r.id); return n; })} />
                <button type="button" aria-label={r.flagged ? "Starred" : "Not starred"} aria-pressed={r.flagged} className="shrink-0 rounded-full p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground" onClick={() => star.mutate(r)}>
                  <Star className={cn("size-4", r.flagged && "fill-warning text-warning")} />
                </button>
                {isDraft ? (
                  <button type="button" aria-label={label} className={linkClass} onClick={() => compose({ kind: "draft", id: r.id })}>{content}</button>
                ) : (
                  <Link href={mailHref(slug, { id: r.id, page, q })} aria-label={label} className={linkClass}>{content}</Link>
                )}
                <span className="hidden shrink-0 items-center pr-1 sm:group-hover:flex">
                  {rowRole !== "archive" && rowRole !== "drafts" && folders.some((f) => f.role === "archive") && (
                    <Button variant="ghost" size="icon" className="size-8 rounded-full" aria-label="Archive" title="Archive" onClick={() => bulk.mutate({ ids: [r.id], action: "archive" })}><Archive /></Button>
                  )}
                  <Button variant="ghost" size="icon" className="size-8 rounded-full" aria-label="Delete" title={rowRole === "trash" ? "Delete forever" : "Delete"} onClick={() => bulk.mutate({ ids: [r.id], action: "trash" })}><Trash2 /></Button>
                  <Button variant="ghost" size="icon" className="size-8 rounded-full" aria-label={r.seen ? "Mark as unread" : "Mark as read"} title={r.seen ? "Mark as unread" : "Mark as read"} onClick={() => bulk.mutate({ ids: [r.id], action: r.seen ? "unread" : "read" })}>
                    {r.seen ? <Mail /> : <MailOpen />}
                  </Button>
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
