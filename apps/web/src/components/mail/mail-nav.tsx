"use client";

import { ChevronDown, PenSquare, Star } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { COMPOSE_EVENT, STARRED, folderIcon, folderLabel, folderSlug, mailHref, useMailbox, useMailFolders } from "@/components/mail/folders";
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

/** The mailbox is connected and its folders are in the menu (so Mail itself isn't the highlighted row). */
export function useMailNavShown(enabled: boolean): boolean {
  const box = useMailbox(enabled);
  const folders = useMailFolders(enabled && !!box.data?.account);
  return !!box.data?.account && !!folders.data;
}

/** Mail's folders, under Mail in the side menu: Inbox, Starred, Sent, Drafts, and the rest under More. */
export function MailNav({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const router = useRouter();
  const box = useMailbox();
  const folders = useMailFolders(!!box.data?.account);
  const [more, setMore] = useState(false);
  useEffect(() => {
    try {
      setMore(localStorage.getItem(MORE_KEY) === "1");
    } catch {
      /* storage unavailable */
    }
  }, []);
  if (!box.data?.account || !folders.data) return null;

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

  const compose = () => {
    onNavigate?.();
    if (pathname.startsWith("/mail")) window.dispatchEvent(new Event(COMPOSE_EVENT));
    else router.push("/mail/inbox?compose=new");
  };

  return (
    <div className="mb-1 ml-[1.15rem] mt-0.5 flex flex-col gap-1 border-l border-sidebar-border pl-2">
      <button
        type="button"
        onClick={compose}
        className="my-1 flex w-fit items-center gap-2 rounded-xl bg-primary px-4 py-2 text-sm font-medium text-primary-foreground shadow-sm transition-colors hover:bg-primary/90"
      >
        <PenSquare className="size-4" aria-hidden /> Compose
      </button>
      <ul aria-label="Mail folders" className="flex flex-col gap-0.5">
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
    </div>
  );
}
