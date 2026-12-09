"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, MessageCircleQuestion, Plus, Search, Send, Trash2 } from "lucide-react";
import Link from "next/link";
import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { AiFeedback } from "@/components/ai/feedback";
import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Card, CardContent } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import type { AskQuestion, AskSetup } from "@/lib/types";
import { cn, formatDateTime } from "@/lib/utils";

const EXAMPLES: Record<string, string> = {
  money_by_period: "How did income and expenses go over the last 3 months?",
  customers: "Which customers paid us less this quarter than the one before?",
  cash_forecast: "How much cash do we expect in the next 60 days?",
  projects: "Which active projects have had no income lately?",
  watchlist: "What's on the Watchlist that needs attention this week?",
  bids: "How are our bids doing on each platform this month?",
  weekly_reports: "What did the weekly reports flag as blockers last week?",
};

type Conversation = { id: string; questions: AskQuestion[] };

/** Plain-language questions about the company, answered by the AI from read-only lookups (reporting/ask.py). */
export default function AskPage() {
  const qc = useQueryClient();
  const setup = useQuery({ queryKey: ["ask-setup"], queryFn: () => api.get<AskSetup>("/reports/ask/setup") });
  const list = useQuery({
    queryKey: ["ask-questions"],
    queryFn: () => api.get<AskQuestion[]>("/reports/ask"),
    // While a question is being answered, look again every second and a half.
    refetchInterval: (q) => (q.state.data?.some((x) => x.status === "running") ? 1500 : false),
  });
  const [current, setCurrent] = useState<string | null>(null); // conversation id; null = a new one
  const [text, setText] = useState("");
  const [forget, setForget] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  const conversations = useMemo<Conversation[]>(() => {
    const by = new Map<string, AskQuestion[]>();
    for (const q of [...(list.data ?? [])].sort((a, b) => a.created_at.localeCompare(b.created_at))) {
      by.set(q.conversation_id, [...(by.get(q.conversation_id) ?? []), q]);
    }
    return [...by.entries()].map(([id, questions]) => ({ id, questions })).reverse();
  }, [list.data]);
  const thread = conversations.find((c) => c.id === current)?.questions ?? [];
  const running = thread.some((q) => q.status === "running");

  // Braces: newer browsers return a Promise from scrollIntoView, which React would take for a clean-up.
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [thread.length, running]);

  const ask = useMutation({
    mutationFn: (question: string) => api.post<AskQuestion>("/reports/ask", { question, conversation_id: current }),
    onSuccess: (q) => {
      qc.setQueryData<AskQuestion[]>(["ask-questions"], (old) => [q, ...(old ?? [])]);
      setCurrent(q.conversation_id);
      setText("");
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not ask"),
  });
  const submit = () => {
    const q = text.trim();
    if (q.length >= 2 && !ask.isPending && !running) ask.mutate(q);
  };

  const s = setup.data;
  if (setup.isError) return <ErrorState error={setup.error} onRetry={() => setup.refetch()} />;
  if (!s || list.isPending) return <TableSkeleton />;

  return (
    <>
      <PageHeader
        title="Ask the ERP"
        description="Ask about income, customers, projects, bids or the team in plain words. The AI looks the figures up, with what you may see, and answers with links to the pages behind them."
        actions={
          <Button variant="outline" onClick={() => setCurrent(null)} disabled={current === null}>
            <Plus /> New conversation
          </Button>
        }
      />
      {!s.ai_ready ? (
        <Card><EmptyState title="AI isn't set up" description="An administrator sets up AI under Settings → AI." /></Card>
      ) : !s.tools.length ? (
        <Card><EmptyState title="Nothing to look into" description="Your role can't see the company-wide reports the answers come from." /></Card>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[16rem_1fr]">
          <nav aria-label="Conversations" className="flex flex-col gap-1 lg:order-none">
            <p className="px-2 text-xs font-semibold text-muted-foreground">Your conversations</p>
            {conversations.length === 0 && <p className="px-2 text-sm text-muted-foreground">None yet.</p>}
            {conversations.map((c) => (
              <div key={c.id} className={cn("group flex items-center rounded-md", c.id === current ? "bg-muted" : "hover:bg-muted/60")}>
                <button type="button" className="min-w-0 flex-1 px-2 py-1.5 text-left text-sm" aria-current={c.id === current ? "true" : undefined} onClick={() => setCurrent(c.id)}>
                  <span className="block truncate">{c.questions[0]!.question}</span>
                  <span className="block text-xs text-muted-foreground">{formatDateTime(c.questions.at(-1)!.created_at)}</span>
                </button>
                <button type="button" aria-label="Delete conversation" className="mr-1 rounded p-1 text-muted-foreground opacity-0 hover:text-destructive focus:opacity-100 group-hover:opacity-100" onClick={() => setForget(c.id)}>
                  <Trash2 className="size-3.5" />
                </button>
              </div>
            ))}
          </nav>

          <div className="flex min-w-0 flex-col gap-4">
            {thread.length === 0 ? (
              <Card>
                <CardContent className="flex flex-col gap-3 pt-6 text-sm">
                  <p className="flex items-center gap-2 font-medium"><MessageCircleQuestion className="size-4 text-primary" /> What would you like to know?</p>
                  <div className="flex flex-wrap gap-2">
                    {s.tools.filter((t) => EXAMPLES[t.name]).slice(0, 5).map((t) => (
                      <button key={t.name} type="button" className="rounded-full border px-3 py-1 text-left text-xs hover:bg-muted" onClick={() => setText(EXAMPLES[t.name]!)}>
                        {EXAMPLES[t.name]}
                      </button>
                    ))}
                  </div>
                  <p className="text-xs text-muted-foreground">It can look into: {s.tools.map((t) => t.label).join(", ")}. People appear to the AI as numbers, never by name.</p>
                </CardContent>
              </Card>
            ) : (
              thread.map((q) => <Exchange key={q.id} q={q} />)
            )}
            <div ref={bottom} />

            <form
              className="sticky bottom-2 flex items-end gap-2 rounded-lg border bg-background p-2 shadow-sm"
              onSubmit={(e) => {
                e.preventDefault();
                submit();
              }}
            >
              <Textarea
                rows={2}
                maxLength={2000}
                value={text}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    submit();
                  }
                }}
                placeholder={current ? "Ask a follow-up…" : "Ask a question…"}
                aria-label="Your question"
                className="min-h-0 resize-none border-0 shadow-none focus-visible:ring-0"
              />
              <Button type="submit" size="icon" aria-label="Ask" loading={ask.isPending} disabled={text.trim().length < 2 || running}>
                {!ask.isPending && <Send />}
              </Button>
            </form>
          </div>
        </div>
      )}
      <ConfirmDialog
        open={forget !== null}
        onOpenChange={(o) => !o && setForget(null)}
        title="Delete this conversation?"
        description="Its questions and answers are removed for good."
        confirmLabel="Delete"
        destructive
        onConfirm={async () => {
          await api.delete(`/reports/ask/conversations/${forget}`);
          if (forget === current) setCurrent(null);
          setForget(null);
          await qc.invalidateQueries({ queryKey: ["ask-questions"] });
        }}
      />
    </>
  );
}

function Exchange({ q }: { q: AskQuestion }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="ml-auto max-w-[85%] whitespace-pre-wrap rounded-lg bg-primary/10 px-3 py-2 text-sm">{q.question}</p>
      <Card>
        <CardContent className="flex flex-col gap-3 pt-4 text-sm">
          {q.status === "running" ? (
            <p className="flex items-center gap-2 text-muted-foreground">
              <Loader2 className="size-4 animate-spin" aria-hidden />
              {q.calls.length ? `Looking things up: ${q.calls.at(-1)!.label}…` : "Thinking about what to look up…"}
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
              <span className="text-xs text-muted-foreground">{q.model} · the AI can be wrong: check a figure on its page before acting on it.</span>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

/** The answer's plain text: paragraphs, "- " and "1. " lists, **bold**, and links to the ERP's own pages only. */
function Answer({ text }: { text: string }) {
  const blocks = text.replace(/\r\n/g, "\n").split(/\n{2,}/).map((b) => b.split("\n").filter((l) => l.trim()));
  return (
    <div className="flex flex-col gap-2 leading-relaxed">
      {blocks.filter((b) => b.length).map((lines, i) => {
        const bullet = /^\s*[-*•]\s+/;
        const numbered = /^\s*\d+[.)]\s+/;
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
              <p>{lines.slice(0, first).map((l, j) => <Fragment key={j}>{j > 0 && <br />}{inline(l.replace(/^#+\s*/, ""))}</Fragment>)}</p>
              <ul className="list-disc pl-5">{lines.slice(first).map((l, j) => <li key={j}>{inline(l.replace(bullet, ""))}</li>)}</ul>
            </div>
          );
        }
        return <p key={i}>{lines.map((l, j) => <Fragment key={j}>{j > 0 && <br />}{inline(l.replace(/^#+\s*/, ""))}</Fragment>)}</p>;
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
        ? <Link key={m.index} href={href} className="text-primary hover:underline">{m[2]}</Link>
        : m[2]);
    }
    at = m.index + m[0].length;
  }
  if (at < line.length) out.push(line.slice(at));
  return out;
}
