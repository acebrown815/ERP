"use client";

import { useQueryClient } from "@tanstack/react-query";
import { ChevronDown, Star } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { STARRED, folderIcon, folderLabel, folderSlug, mailHref, useMailbox, useMailFolders } from "@/components/mail/folders";
import type { MailFolder } from "@/lib/types";
import { cn } from "@/lib/utils";

const MORE_KEY = "nav.mail.more";
const PRIMARY = ["inbox", "starred", "sent", "drafts"];

type Entry = { slug: string; label: string; icon: typeof Star; count: number; bold: boolean };

function entry(f: MailFolder): Entry {
  // Like Gmail: unread for Inbox, Spam and your own folders; how many for Drafts; nothing for Sent, Trash, Archive.
  const count = f.role === "drafts" ? f.total : f.role === "sent" || f.role === "trash" || f.role === "archive" ? 0 : f.unread;
  return { slug: folderSlug(f), label: folderLabel(f), icon: folderIcon(f), count, bold: f.role !== "drafts" && count > 0 };
}

/** The mailbox is connected and copied, so its folders go in the menu under Mail. Until then (just connected at
 * sign-in: the first copy starts when Mail is opened), Mail stays a link to Mail. */
export function useMailNavShown(enabled: boolean): boolean {
  const box = useMailbox(enabled);
  const folders = useMailFolders(enabled && !!box.data?.account);
  return !!box.data?.account && !!folders.data?.length;
}

/** Mail's folders, under Mail in the side menu: Inbox, Starred, Sent, Drafts, and the rest under More. */
export function MailNav({ id, onNavigate }: { id?: string; onNavigate?: () => void }) {
  const pathname = usePathname();
  const qc = useQueryClient();
  const box = useMailbox();
  const folders = useMailFolders(!!box.data?.account);
  const [more, setMore] = useState(false);
  // New mail copied (on any page): the unread counts follow within seconds.
  const synced = box.data?.account?.last_synced_at;
  useEffect(() => {
    if (synced) qc.invalidateQueries({ queryKey: ["mail", "folders"] });
  }, [synced, qc]);
  useEffect(() => {
    try {
      setMore(localStorage.getItem(MORE_KEY) === "1");
    } catch {
      /* storage unavailable */
    }
  }, []);
  if (!box.data?.account || !folders.data?.length) return null;

  const current = pathname.startsWith("/mail/") ? decodeURIComponent(pathname.split("/")[2] ?? "") : "";
  const all: Entry[] = folders.data.map(entry);
  const starred: Entry = { slug: STARRED, label: "Starred", icon: Star, count: 0, bold: false };
  const withStarred = [...all.slice(0, 1), starred, ...all.slice(1)];
  const primary = PRIMARY.map((s) => withStarred.find((e) => e.slug === s)).filter((e): e is Entry => !!e);
  const rest = withStarred.filter((e) => !primary.includes(e));
  const showRest = more || rest.some((e) => e.slug === current);
  const toggle = () => {
    setMore((m) => {
      try {
        localStorage.setItem(MORE_KEY, m ? "0" : "1");
      } catch {
        /* storage unavailable */
      }
      return !m;
    });
  };

  const row = (e: Entry) => {
    const Icon = e.icon;
    const active = e.slug === current;
    return (
      <li key={e.slug}>
        <Link
          href={mailHref(e.slug)}
          onClick={onNavigate}
          aria-current={active ? "page" : undefined}
          className={cn(
            "flex items-center gap-2.5 rounded-md px-2 py-1.5 text-sm text-sidebar-foreground transition-colors hover:bg-sidebar-active hover:text-white",
            active && "bg-sidebar-active font-medium text-white",
            e.bold && "font-semibold text-white",
          )}
        >
          <Icon className={cn("size-4 shrink-0", active ? "text-primary" : "text-sidebar-muted")} aria-hidden />
          <span className="truncate">{e.label}</span>
          {e.count > 0 && <span className="ml-auto text-xs tabular-nums">{e.count > 999 ? "999+" : e.count}</span>}
        </Link>
      </li>
    );
  };

  return (
    <ul id={id} aria-label="Mail folders" className="mb-1 ml-[1.15rem] mt-0.5 flex flex-col gap-0.5 border-l border-sidebar-border pl-2">
      {primary.map(row)}
      {rest.length > 0 && (
        <li>
          <button
            type="button"
            aria-expanded={showRest}
            onClick={toggle}
            className="flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-sm text-sidebar-foreground transition-colors hover:bg-sidebar-active hover:text-white"
          >
            <ChevronDown className={cn("size-4 shrink-0 text-sidebar-muted transition-transform", showRest && "rotate-180")} aria-hidden />
            <span>{showRest ? "Less" : "More"}</span>
          </button>
        </li>
      )}
      {showRest && rest.map(row)}
    </ul>
  );
}
