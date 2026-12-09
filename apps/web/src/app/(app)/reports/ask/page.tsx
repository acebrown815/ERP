"use client";

import { MessageCircleQuestion, Plus, Send, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { EXAMPLES, Exchange, HOW_TO, sendOnEnter, useAsk, useAskSetup } from "@/components/ai/ask";
import { ConfirmDialog } from "@/components/erp/confirm-dialog";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Card, CardContent } from "@/components/ui/misc";
import { cn, formatDateTime } from "@/lib/utils";

/** Questions in plain words, answered by the AI from read-only lookups (reporting/ask.py). The same conversations as
 * the chat bubble on every other page (components/ai/ask-bubble.tsx). */
export default function AskPage() {
  const setup = useAskSetup();
  const a = useAsk();
  const [forget, setForget] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  // Braces: newer browsers return a Promise from scrollIntoView, which React would take for a clean-up.
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [a.thread.length, a.running]);

  const s = setup.data;
  if (setup.isError) return <ErrorState error={setup.error} onRetry={() => setup.refetch()} />;
  if (!s || a.list.isPending) return <TableSkeleton />;
  const examples = [...s.tools.filter((t) => EXAMPLES[t.name]).slice(0, 4).map((t) => EXAMPLES[t.name]!), ...HOW_TO.slice(0, 1)];

  return (
    <>
      <PageHeader
        title="Ask the ERP"
        description="Ask about the figures you may see, or how to do something in the ERP, in plain words. Answers link to the pages behind them. The chat bubble on every page holds the same conversations."
        actions={
          <Button variant="outline" onClick={() => a.setCurrent(null)} disabled={a.current === null}>
            <Plus /> New conversation
          </Button>
        }
      />
      {!s.ai_ready ? (
        <Card><EmptyState title="AI isn't set up" description="An administrator sets up AI under Settings → AI." /></Card>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[16rem_1fr]">
          <nav aria-label="Conversations" className="flex flex-col gap-1">
            <p className="px-2 text-xs font-semibold text-muted-foreground">Your conversations</p>
            {a.conversations.length === 0 && <p className="px-2 text-sm text-muted-foreground">None yet.</p>}
            {a.conversations.map((c) => (
              <div key={c.id} className={cn("group flex items-center rounded-md", c.id === a.current ? "bg-muted" : "hover:bg-muted/60")}>
                <button type="button" className="min-w-0 flex-1 px-2 py-1.5 text-left text-sm" aria-current={c.id === a.current ? "true" : undefined} onClick={() => a.setCurrent(c.id)}>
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
            {a.thread.length === 0 ? (
              <Card>
                <CardContent className="flex flex-col gap-3 pt-6 text-sm">
                  <p className="flex items-center gap-2 font-medium"><MessageCircleQuestion className="size-4 text-primary" /> What would you like to know?</p>
                  <div className="flex flex-wrap gap-2">
                    {examples.map((x) => (
                      <button key={x} type="button" className="rounded-full border px-3 py-1 text-left text-xs hover:bg-muted" onClick={() => a.setDraft(x)}>{x}</button>
                    ))}
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {s.tools.length ? <>It can look into: {s.tools.map((t) => t.label).join(", ")}. </> : null}
                    People appear to the AI as numbers, never by name.
                  </p>
                </CardContent>
              </Card>
            ) : (
              a.thread.map((q) => <Exchange key={q.id} q={q} />)
            )}
            <div ref={bottom} />

            <form
              className="sticky bottom-2 flex items-end gap-2 rounded-lg border bg-background p-2 shadow-sm"
              onSubmit={(e) => {
                e.preventDefault();
                a.submit();
              }}
            >
              <Textarea
                rows={2}
                maxLength={2000}
                value={a.draft}
                onChange={(e) => a.setDraft(e.target.value)}
                onKeyDown={sendOnEnter(a.submit)}
                placeholder={a.current ? "Ask a follow-up…" : "Ask a question…"}
                aria-label="Your question"
                className="min-h-0 resize-none border-0 shadow-none focus-visible:ring-0"
              />
              <Button type="submit" size="icon" aria-label="Ask" loading={a.ask.isPending} disabled={a.draft.trim().length < 2 || a.running}>
                {!a.ask.isPending && <Send />}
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
          if (forget) await a.forget(forget);
          setForget(null);
        }}
      />
    </>
  );
}
