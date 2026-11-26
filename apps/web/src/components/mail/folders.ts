"use client";

import { useQuery } from "@tanstack/react-query";
import { Archive, FileText, Folder, Inbox, Search, Send, ShieldAlert, Star, Trash2, type LucideIcon } from "lucide-react";

import { api, ApiError } from "@/lib/api";
import type { Mailbox, MailFolder } from "@/lib/types";

/** Each folder's place in the address bar: /mail/inbox, /mail/sent… (a folder of your own: /mail/<its id>). */
const ROLE_SLUG: Record<string, string> = { inbox: "inbox", sent: "sent", drafts: "drafts", junk: "spam", trash: "trash", archive: "archive" };
const ROLE_LABEL: Record<string, string> = { inbox: "Inbox", sent: "Sent", drafts: "Drafts", junk: "Spam", trash: "Trash", archive: "Archive" };
const ROLE_ICON: Record<string, LucideIcon> = { inbox: Inbox, sent: Send, drafts: FileText, junk: ShieldAlert, trash: Trash2, archive: Archive };

export const STARRED = "starred";
export const SEARCH = "search";
export const PAGE_SIZE = 50;

export function folderSlug(f: MailFolder): string {
  return (f.role && ROLE_SLUG[f.role]) || f.id;
}

export function folderLabel(f: MailFolder): string {
  return (f.role && ROLE_LABEL[f.role]) || f.name;
}

export function folderIcon(f: MailFolder): LucideIcon {
  return (f.role && ROLE_ICON[f.role]) || Folder;
}

/** What a list shows: one folder, the starred emails of every folder, or a search of the whole mailbox. */
export type MailView =
  | { kind: "folder"; slug: string; label: string; icon: LucideIcon; folder: MailFolder }
  | { kind: "starred"; slug: string; label: string; icon: LucideIcon }
  | { kind: "search"; slug: string; label: string; icon: LucideIcon; q: string };

export function findView(slug: string, folders: MailFolder[], q: string): MailView | null {
  if (slug === STARRED) return { kind: "starred", slug, label: "Starred", icon: Star };
  if (slug === SEARCH) return { kind: "search", slug, label: q ? `Search results for “${q}”` : "Search", icon: Search, q };
  const folder = folders.find((f) => folderSlug(f) === slug);
  return folder ? { kind: "folder", slug, label: folderLabel(folder), icon: folderIcon(folder), folder } : null;
}

/** The list request for a view: the same key in the list and in the reader (for its newer / older arrows). */
export function listQuery(view: MailView, page: number) {
  const params =
    view.kind === "folder" ? { folder_id: view.folder.id } : view.kind === "starred" ? { flagged: true } : { q: view.q };
  return {
    queryKey: ["mail", "list", view.slug, view.kind === "search" ? view.q : "", page] as const,
    params: { ...params, page, page_size: PAGE_SIZE },
  };
}

/** A link to a view (or to an email in it), keeping the page you were on and the search. */
export function mailHref(slug: string, opts: { id?: string; page?: number; q?: string } = {}): string {
  const qs = new URLSearchParams();
  if (opts.q) qs.set("q", opts.q);
  if (opts.page && opts.page > 1) qs.set("page", String(opts.page));
  const tail = qs.toString();
  return `/mail/${encodeURIComponent(slug)}${opts.id ? `/${opts.id}` : ""}${tail ? `?${tail}` : ""}`;
}

/** The mailbox, checked every few seconds: when the worker has copied new mail (it watches the Inbox and copies
 * new mail the moment it arrives), `last_synced_at` moves on and Mail shows it (mail-shell.tsx). A small read of
 * the database, never of the mail server; paused while the tab is in the background. Every 5 seconds while Mail
 * is open, every 15 elsewhere (for the unread counts in the side menu). */
export function useMailbox(enabled = true, everyMs = 15_000) {
  return useQuery({
    queryKey: ["mail", "account"],
    queryFn: () => api.get<Mailbox>("/mail/account"),
    enabled,
    staleTime: 0,
    refetchInterval: (query) => (query.state.data?.account?.status === "syncing" ? 3000 : everyMs),
  });
}

export function useMailFolders(enabled: boolean) {
  return useQuery({
    queryKey: ["mail", "folders"],
    queryFn: () => api.get<MailFolder[]>("/mail/folders"),
    enabled,
    refetchInterval: 30_000,
    retry: (count, err) => !(err instanceof ApiError && err.status === 404) && count < 2,
  });
}

export function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? [err.message, ...err.errors.map((e) => e.message)].join(" · ") : fallback;
}

/** Gmail-style dates: the time today, the day this year, the full date before that. */
export function when(iso: string): string {
  const d = new Date(iso);
  const now = new Date();
  if (d.toDateString() === now.toDateString()) return d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  return d.toLocaleDateString(undefined, d.getFullYear() === now.getFullYear() ? { day: "numeric", month: "short" } : { day: "numeric", month: "numeric", year: "2-digit" });
}

export function fileSize(bytes: number): string {
  return bytes < 1024 ? `${bytes} B` : bytes < 1024 * 1024 ? `${Math.round(bytes / 1024)} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
