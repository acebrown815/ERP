"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ListTodo, RefreshCw, Sparkles, Target } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle, Skeleton } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import { useCan } from "@/lib/session";
import type { WeeklyInsightState } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

/** The AI summary of someone's recent weekly reports (apps/api/app/modules/work_reports/insights.py). Made again by
 * itself when their reports changed since the last one, once per visit; Refresh makes it again. */
export function InsightCard({ employeeId, own }: { employeeId: string; own: boolean }) {
  const qc = useQueryClient();
  const can = useCan();
  const key = ["weekly", "insight", employeeId];
  const q = useQuery({ queryKey: key, queryFn: () => api.get<WeeklyInsightState>(`/work-reports/people/${employeeId}/insight`) });
  const make = useMutation({
    mutationFn: () => api.post<WeeklyInsightState>(`/work-reports/people/${employeeId}/insight`),
    onSuccess: (s) => {
      qc.setQueryData(key, s);
      qc.invalidateQueries({ queryKey: ["weekly", "team"] });
    },
  });
  const tried = useRef(false);
  const s = q.data;
  useEffect(() => {
    if (s?.available && s.has_reports && s.stale && !tried.current) {
      tried.current = true;
      make.mutate();
    }
  }, [s, make]);

  if (!s) return null;
  if (!s.available) {
    return can("settings.manage") ? (
      <Card className="mb-6 border-dashed">
        <CardContent className="flex flex-wrap items-center gap-3 py-4 text-sm text-muted-foreground">
          <Sparkles className="size-4" aria-hidden />
          An AI summary of these reports (what&apos;s still open, what to focus on, risks) appears here once AI is set up.
          <Button variant="outline" size="sm" className="ml-auto" asChild><Link href="/settings/ai">Set up AI</Link></Button>
        </CardContent>
      </Card>
    ) : null;
  }
  if (!s.has_reports) return null;
  const i = s.insight;
  const error = make.error instanceof ApiError ? make.error.message : make.isError ? "Could not make the summary" : null;

  return (
    <Card className="mb-6 overflow-hidden border-primary/25 bg-gradient-to-br from-primary/[0.05] via-card to-card">
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <CardTitle className="flex items-center gap-2"><Sparkles className="size-4 text-primary" aria-hidden /> AI summary</CardTitle>
          <CardDescription>
            {own ? "From your" : "From their"} weekly reports of the last 8 weeks.{" "}
            {i && <>Made {formatDateTime(i.generated_at)} by {i.model}{s.stale && !make.isPending ? "; the reports changed since" : ""}.</>}
          </CardDescription>
        </div>
        <Button variant="outline" size="sm" loading={make.isPending} onClick={() => make.mutate()}>{!make.isPending && <RefreshCw />} Refresh</Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        {error && <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}
        {!i ? (
          make.isPending ? (
            <div className="flex flex-col gap-2" aria-label="Reading the reports">
              <p className="text-sm text-muted-foreground">Reading the reports… this takes a few seconds.</p>
              <Skeleton className="h-6 w-3/4" />
              <Skeleton className="h-16 w-full" />
            </div>
          ) : null
        ) : (
          <>
            <div>
              <p className="text-lg font-semibold leading-snug">{i.headline}</p>
              {i.summary && <p className="mt-1 text-sm text-muted-foreground">{i.summary}</p>}
            </div>
            <div className="grid gap-5 md:grid-cols-2">
              <section>
                <h3 className="mb-2 flex items-center gap-1.5 text-sm font-semibold"><Target className="size-4 text-primary" aria-hidden /> Suggested focus</h3>
                {i.suggested_focus.length === 0 ? <p className="text-sm text-muted-foreground">Nothing in particular.</p> : (
                  <ol className="flex flex-col gap-2 text-sm">
                    {i.suggested_focus.map((f, n) => (
                      <li key={n} className="flex gap-2">
                        <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary">{n + 1}</span>
                        <span><span className="font-medium">{f.task}</span>{f.why && <span className="block text-xs text-muted-foreground">{f.why}</span>}</span>
                      </li>
                    ))}
                  </ol>
                )}
              </section>
              <section>
                <h3 className="mb-2 flex items-center gap-1.5 text-sm font-semibold"><ListTodo className="size-4 text-primary" aria-hidden /> Still open</h3>
                {i.still_open.length === 0 ? <p className="text-sm text-muted-foreground">Nothing carried over.</p> : (
                  <ul className="flex flex-col gap-2 text-sm">
                    {i.still_open.map((o, n) => (
                      <li key={n}>
                        {o.task}
                        <span className="block text-xs text-muted-foreground">
                          Planned {o.weeks_planned === 1 ? "once" : `${o.weeks_planned} weeks`}{o.first_planned && `, since ${o.first_planned}`}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>
            {i.prioritisation && (
              <section>
                <h3 className="mb-1 text-sm font-semibold">{own ? "How you prioritise" : "How they prioritise"}</h3>
                <p className="text-sm text-muted-foreground">{i.prioritisation}</p>
              </section>
            )}
            {i.risks.length > 0 && (
              <section className="rounded-md border border-warning/40 bg-warning/5 p-3">
                <h3 className="mb-1 flex items-center gap-1.5 text-sm font-semibold"><AlertTriangle className="size-4 text-warning" aria-hidden /> Watch out for</h3>
                <ul className="list-disc pl-5 text-sm">{i.risks.map((r, n) => <li key={n}>{r}</li>)}</ul>
              </section>
            )}
          </>
        )}
        <p className="text-xs text-muted-foreground">Written by AI from the reports alone: a starting point for a conversation, not a rating.</p>
      </CardContent>
    </Card>
  );
}
