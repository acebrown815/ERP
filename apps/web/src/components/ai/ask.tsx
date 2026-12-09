"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Search } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Fragment, useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { AiFeedback } from "@/components/ai/feedback";
import { api, ApiError } from "@/lib/api";
import { canSee, findNavItem, NAV } from "@/lib/nav";
import { useMe } from "@/lib/session";
import type { AskQuestion, AskSetup } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Ask the ERP (reporting/ask.py), shared by its page and the chat bubble on every other page. */

export const EXAMPLES: Record<string, string> = {
  my_performance: "How is my revenue this quarter compared with the one before?",
  my_money: "Which customers did my revenue come from in the last 6 months?",
  my_weekly_reports: "What did I report as blockers in the last few weeks?",
  money_by_period: "How did income and expenses go over the last 3 months?",
  expenses_by_category: "What did we spend most on in the last 90 days?",
  customers: "Which customers paid us less this quarter than the one before?",
  cash_forecast: "How much cash do we expect over the next 3 months?",
  projects: "Which active projects have had no income lately?",
  watchlist: "What's on the Watchlist that needs attention this week?",
  bids: "How are our bids doing on each platform this month?",
  weekly_reports: "What did the weekly reports flag as blockers last week?",
};

/** Questions about using the ERP, which anyone may ask. */
export const HOW_TO = ["Where do I see my salary?", "How do I record a payment from a customer?"];

export type Conversation = { id: string; questions: AskQuestion[] };
type PageRef = { label: string; href: string; group?: string };

const KEYS = { conversation: "erp.ask.conversation", draft: "erp.ask.draft" };

/** A value kept in this browser, so the chat is where it was after a refresh. Read after mounting (the server
 * render can't see localStorage), written on every change. */
export function usePersisted<T>(key: string, initial: T): [T, (v: T) => void] {
  const [value, setValue] = useState<T>(initial);
  useEffect(() => {
    try {
      const raw = localStorage.getItem(key);
      if (raw !== null) setValue(JSON.parse(raw) as T);
    } catch {
      /* storage unavailable or unreadable: start fresh */
    }
  }, [key]);
  const set = useCallback(
    (v: T) => {
      setValue(v);
      try {
        localStorage.setItem(key, JSON.stringify(v));
      } catch {
        /* storage unavailable: kept for this page view */
      }
    },
    [key],
  );
  return [value, set];
}

/** The menu's pages this person can open: sent with each question, so "where do I..." gets a link. */
function useVisiblePages(): PageRef[] {
  const me = useMe();
  return useMemo(() => {
    const isAdmin = me.roles.some((r) => r.key === "admin");
    const seen = new Set<string>();
    const out: PageRef[] = [];
    for (const section of NAV) {
      for (const item of section.items) {
        if (!canSee(item, me.permissions, me.restricted_access, isAdmin)) continue;
        for (const page of [item, ...(item.tabs ?? []).filter((t) => canSee(t, me.permissions, me.restricted_access, isAdmin))]) {
          if (seen.has(page.href)) continue;
          seen.add(page.href);
          out.push({ label: page === item ? page.label : `${item.label} › ${page.label}`, href: page.href, group: section.label });
        }
      }
    }
    return out.slice(0, 200);
  }, [me]);
}

/** Where the question is asked from: the page's own heading (e.g. the project's name), else its menu label. */
function here(pathname: string): PageRef {
  const heading = document.querySelector("main h1")?.textContent?.trim();
  const label = heading || findNavItem(pathname)?.label || pathname;
  return { label: label.slice(0, 120), href: (pathname + window.location.search).slice(0, 300) };
}

export function useAskSetup(enabled = true) {
  return useQuery({
    queryKey: ["ask-setup"],
    queryFn: () => api.get<AskSetup>("/reports/ask/setup"),
    staleTime: 5 * 60_000,
    enabled,
  });
}

export function useAsk(enabled = true) {
  const qc = useQueryClient();
  const pathname = usePathname();
  const pages = useVisiblePages();
  const list = useQuery({
    queryKey: ["ask-questions"],
    queryFn: () => api.get<AskQuestion[]>("/reports/ask"),
    enabled,
    // While a question is being answered, look again every second and a half.
    refetchInterval: (q) => (q.state.data?.some((x) => x.status === "running") ? 1500 : false),
  });
  const [current, setCurrent] = usePersisted<string | null>(KEYS.conversation, null);
  const [draft, setDraft] = usePersisted(KEYS.draft, "");

  const conversations = useMemo<Conversation[]>(() => {
    const by = new Map<string, AskQuestion[]>();
    for (const q of [...(list.data ?? [])].sort((a, b) => a.created_at.localeCompare(b.created_at))) {
      by.set(q.conversation_id, [...(by.get(q.conversation_id) ?? []), q]);
    }
    return [...by.entries()].map(([id, questions]) => ({ id, questions })).reverse();
  }, [list.data]);
  const thread = conversations.find((c) => c.id === current)?.questions ?? [];
  const running = thread.some((q) => q.status === "running");

  // The remembered conversation was deleted (here or in another tab): start a new one.
  useEffect(() => {
    if (list.data && current && !conversations.some((c) => c.id === current)) setCurrent(null);
  }, [list.data, current, conversations, setCurrent]);

  const ask = useMutation({
    mutationFn: (question: string) =>
      api.post<AskQuestion>("/reports/ask", { question, conversation_id: current, pages, page: here(pathname) }),
    onSuccess: (q) => {
      qc.setQueryData<AskQuestion[]>(["ask-questions"], (old) => [q, ...(old ?? [])]);
      setCurrent(q.conversation_id);
      setDraft("");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not ask"),
  });
  const submit = () => {
    const q = draft.trim();
    if (q.length >= 2 && !ask.isPending && !running) ask.mutate(q);
  };
  const forget = async (id: string) => {
    await api.delete(`/reports/ask/conversations/${id}`);
    if (id === current) setCurrent(null);
    await qc.invalidateQueries({ queryKey: ["ask-questions"] });
  };

  return { list, conversations, thread, running, current, setCurrent, draft, setDraft, ask, submit, forget };
}

/** Enter sends, Shift+Enter is a new line. */
export function sendOnEnter(submit: () => void) {
  return (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };
}

export function Exchange({ q, compact = false }: { q: AskQuestion; compact?: boolean }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="ml-auto max-w-[85%] whitespace-pre-wrap rounded-lg bg-primary/10 px-3 py-2 text-sm">{q.question}</p>
      <div className={cn("flex flex-col gap-3 text-sm", compact ? "rounded-lg bg-muted/50 px-3 py-2" : "rounded-lg border bg-card p-4")}>
        {q.status === "running" ? (
          <p className="flex items-center gap-2 text-muted-foreground">
            <Loader2 className="size-4 animate-spin" aria-hidden />
            {q.calls.length ? `Looking things up: ${q.calls.at(-1)!.label}…` : "Thinking…"}
          </p>
        ) : q.status === "failed" ? (
          <p role="alert" className="text-destructive">{q.error ?? "It couldn't answer: ask again."}</p>
        ) : (
          <Answer text={q.answer ?? ""} />
        )}
        {q.status !== "running" && q.calls.length > 0 && (
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
            <Search className="size-3" aria-hidden /> Looked up:
            {[...new Set(q.calls.map((c) => c.label))].map((l) => <span key={l} className="rounded bg-muted px-1.5 py-0.5">{l}</span>)}
          </p>
        )}
        {q.status === "ready" && (
          <div className="flex flex-wrap items-start justify-between gap-2 border-t pt-2">
            <AiFeedback feature="ask" subjectId={q.id} model={q.model} promptVersion={q.prompt_version} />
            {!compact && <span className="text-xs text-muted-foreground">{q.model} · the AI can be wrong: check a figure on its page before acting on it.</span>}
          </div>
        )}
      </div>
    </div>
  );
}

/** The answer's plain text: paragraphs, "- " and "1. " lists, **bold**, and links to the ERP's own pages only. */
export function Answer({ text }: { text: string }) {
  const blocks = text.replace(/\r\n/g, "\n").split(/\n{2,}/).map((b) => b.split("\n").filter((l) => l.trim()));
  const bullet = /^\s*[-*•]\s+/;
  const numbered = /^\s*\d+[.)]\s+/;
  const para = (lines: string[]) => lines.map((l, j) => <Fragment key={j}>{j > 0 && <br />}{inline(l.replace(/^#+\s*/, ""))}</Fragment>);
  return (
    <div className="flex flex-col gap-2 leading-relaxed">
      {blocks.filter((b) => b.length).map((lines, i) => {
        if (lines.every((l) => bullet.test(l))) {
          return <ul key={i} className="list-disc pl-5">{lines.map((l, j) => <li key={j}>{inline(l.replace(bullet, ""))}</li>)}</ul>;
        }
        if (lines.every((l) => numbered.test(l))) {
          return <ol key={i} className="list-decimal pl-5">{lines.map((l, j) => <li key={j}>{inline(l.replace(numbered, ""))}</li>)}</ol>;
        }
        // A paragraph that leads into a list: "Figures:\n- a\n- b".
        const first = lines.findIndex((l) => bullet.test(l));
        if (first > 0 && lines.slice(first).every((l) => bullet.test(l))) {
          return (
            <div key={i}>
              <p>{para(lines.slice(0, first))}</p>
              <ul className="list-disc pl-5">{lines.slice(first).map((l, j) => <li key={j}>{inline(l.replace(bullet, ""))}</li>)}</ul>
            </div>
          );
        }
        return <p key={i}>{para(lines)}</p>;
      })}
    </div>
  );
}

const INLINE = /\*\*(.+?)\*\*|\[([^\]]+)\]\(([^)\s]+)\)/g;

function inline(line: string): ReactNode[] {
  const out: ReactNode[] = [];
  let at = 0;
  for (const m of line.matchAll(INLINE)) {
    if (m.index > at) out.push(line.slice(at, m.index));
    if (m[1] !== undefined) {
      out.push(<strong key={m.index}>{m[1]}</strong>);
    } else {
      const href = m[3]!;
      // Only the ERP's own pages: anything else shows as plain text.
      out.push(href.startsWith("/") && !href.startsWith("//")
        ? <Link key={m.index} href={href} className="font-medium text-primary underline-offset-2 hover:underline">{m[2]}</Link>
        : m[2]);
    }
    at = m.index + m[0].length;
  }
  if (at < line.length) out.push(line.slice(at));
  return out;
}
