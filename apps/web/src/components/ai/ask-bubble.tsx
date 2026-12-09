"use client";

import { History, Maximize2, MessageCircleQuestion, Plus, Send, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { EXAMPLES, Exchange, HOW_TO, sendOnEnter, useAsk, useAskSetup, usePersisted } from "@/components/ai/ask";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { useMe } from "@/lib/session";
import { cn, formatDateTime } from "@/lib/utils";

/** Ask the ERP from any page: a button in the bottom-right corner that opens a chat panel. Open or closed, the
 * conversation and an unsent question are kept in this browser, so a refresh leaves it as it was; the questions
 * themselves are on the server, and an answer still being worked out carries on. */
export function AskBubble() {
  const me = useMe();
  const pathname = usePathname();
  const allowed = !me.restricted_access && pathname !== "/reports/ask";
  const setup = useAskSetup(!me.restricted_access);
  if (!allowed || !setup.data?.ai_ready) return null;
  return <Bubble tools={setup.data.tools} />;
}

function Bubble({ tools }: { tools: { name: string; label: string }[] }) {
  const [open, setOpen] = usePersisted("erp.ask.open", false);
  const a = useAsk(open);
  const conversation = a.current; // a conversation id, not a ref
  const [history, setHistory] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (open) bottom.current?.scrollIntoView({ block: "end" });
  }, [open, a.thread.length, a.running]);
  useEffect(() => {
    if (open) input.current?.focus();
  }, [open, conversation]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, setOpen]);

  const examples = [...tools.filter((t) => EXAMPLES[t.name]).slice(0, 2).map((t) => EXAMPLES[t.name]!), ...HOW_TO];

  return (
    <>
      {open && (
        <section
          aria-label="Ask the ERP"
          className="fixed inset-x-2 bottom-20 z-30 flex h-[min(40rem,calc(100dvh-6.5rem))] flex-col overflow-hidden rounded-xl border bg-background shadow-2xl sm:inset-x-auto sm:right-5 sm:w-[26rem]"
        >
          <header className="flex items-center gap-1 border-b px-3 py-2">
            <MessageCircleQuestion className="size-4 text-primary" aria-hidden />
            <h2 className="mr-auto text-sm font-semibold">Ask the ERP</h2>
            <Button variant="ghost" size="icon" className="size-8" aria-label="Your conversations" aria-pressed={history} title="Your conversations" onClick={() => setHistory(!history)}>
              <History />
            </Button>
            <Button variant="ghost" size="icon" className="size-8" aria-label="New conversation" title="New conversation" disabled={a.current === null && !history}
              onClick={() => {
                a.setCurrent(null);
                setHistory(false);
              }}>
              <Plus />
            </Button>
            <Button variant="ghost" size="icon" className="size-8" asChild>
              <Link href="/reports/ask" aria-label="Open the full page" title="Open the full page" onClick={() => setOpen(false)}><Maximize2 /></Link>
            </Button>
            <Button variant="ghost" size="icon" className="size-8" aria-label="Close" title="Close" onClick={() => setOpen(false)}>
              <X />
            </Button>
          </header>

          <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-3">
            {history ? (
              <nav aria-label="Your conversations" className="flex flex-col gap-1">
                {a.conversations.length === 0 && <p className="text-sm text-muted-foreground">No conversations yet.</p>}
                {a.conversations.map((c) => (
                  <button key={c.id} type="button"
                    className={cn("rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted", c.id === a.current && "bg-muted")}
                    onClick={() => {
                      a.setCurrent(c.id);
                      setHistory(false);
                    }}>
                    <span className="block truncate">{c.questions[0]!.question}</span>
                    <span className="block text-xs text-muted-foreground">{formatDateTime(c.questions.at(-1)!.created_at)}</span>
                  </button>
                ))}
              </nav>
            ) : a.thread.length === 0 ? (
              <div className="flex flex-col gap-3 text-sm">
                <p className="text-muted-foreground">
                  Ask about {tools.length ? "the figures you may see, " : ""}where to find something, or how to do it. Answers link to the pages.
                </p>
                <div className="flex flex-col items-start gap-2">
                  {examples.map((x) => (
                    <button key={x} type="button" className="rounded-full border px-3 py-1 text-left text-xs hover:bg-muted" onClick={() => a.setDraft(x)}>{x}</button>
                  ))}
                </div>
              </div>
            ) : (
              a.thread.map((q) => <Exchange key={q.id} q={q} compact />)
            )}
            <div ref={bottom} />
          </div>

          <form
            className="flex items-end gap-2 border-t p-2"
            onSubmit={(e) => {
              e.preventDefault();
              setHistory(false);
              a.submit();
            }}
          >
            <Textarea
              ref={input}
              rows={2}
              maxLength={2000}
              value={a.draft}
              onChange={(e) => a.setDraft(e.target.value)}
              onKeyDown={sendOnEnter(() => {
                setHistory(false);
                a.submit();
              })}
              placeholder={a.current ? "Ask a follow-up…" : "Ask a question…"}
              aria-label="Your question"
              className="min-h-0 resize-none border-0 shadow-none focus-visible:ring-0"
            />
            <Button type="submit" size="icon" aria-label="Ask" loading={a.ask.isPending} disabled={a.draft.trim().length < 2 || a.running}>
              {!a.ask.isPending && <Send />}
            </Button>
          </form>
        </section>
      )}
      <button
        type="button"
        aria-label={open ? "Close Ask the ERP" : "Ask the ERP"}
        aria-expanded={open}
        title="Ask the ERP"
        onClick={() => setOpen(!open)}
        className="fixed bottom-5 right-5 z-30 flex size-12 items-center justify-center rounded-full bg-primary text-primary-foreground shadow-lg transition-transform hover:scale-105 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
      >
        {open ? <X className="size-5" /> : <MessageCircleQuestion className="size-5" />}
      </button>
    </>
  );
}
