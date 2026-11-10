"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ChartLine, HandHelping, MessageSquare } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { StatTile } from "@/components/charts/charts";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Button } from "@/components/ui/button";
import { Badge, Card, CardContent } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { Rating, StateBadge, WeekNav } from "@/components/weekly/shared";
import { api } from "@/lib/api";
import type { WeeklyTeam } from "@/lib/types";

function Team() {
  const params = useSearchParams();
  const router = useRouter();
  const week = params.get("week") ?? undefined;
  const q = useQuery({ queryKey: ["weekly", "team", week ?? "current"], queryFn: () => api.get<WeeklyTeam>("/work-reports/team", { week }) });
  if (q.isError) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const d = q.data;
  if (!d) return <TableSkeleton />;
  const latest = d.this_week;
  const count = (states: string[]) => d.rows.filter((r) => states.includes(r.state)).length;
  const helping = d.rows.filter((r) => r.need_help).length;
  return (
    <>
      <PageHeader
        title="Team reports"
        description={`Weekly reports from the people who report to you. Due ${d.due_text}.`}
        actions={<Button variant="outline" asChild><Link href="/weekly-report"><ArrowLeft /> My report</Link></Button>}
      />
      <div className="mb-4">
        <WeekNav week={d.week_start} latest={latest} onChange={(w) => router.replace(w === latest ? "/weekly-report/team" : `/weekly-report/team?week=${w}`)} />
      </div>
      <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatTile label="Submitted" value={`${count(["submitted", "late"])} of ${d.rows.length}`} hint={count(["late"]) ? `${count(["late"])} late` : undefined} />
        <StatTile label={d.deadline_passed ? "Missing" : "Not submitted yet"} value={count(["missing", "draft", "not_due"])} tone={d.deadline_passed && count(["missing"]) ? "bad" : undefined} />
        <StatTile label="Need help" value={helping} tone={helping ? "bad" : undefined} />
        <StatTile label="Waiting for your review" value={d.rows.filter((r) => r.report_id && !r.manager_rating).length} />
      </div>
      {d.rows.length === 0 ? (
        <EmptyState title="No one to report this week" description="People who report to you appear here once they have a sign-in." />
      ) : (
        <Card>
          <CardContent className="overflow-x-auto p-0">
            <Table>
              <THead>
                <TR>
                  <TH>Person</TH><TH>Status</TH><TH>Projects</TH><TH className="text-right">Their rating</TH><TH className="text-right">Your rating</TH><TH className="text-right">Comments</TH><TH><span className="sr-only">Actions</span></TH>
                </TR>
              </THead>
              <TBody>
                {d.rows.map((r) => (
                  <TR key={r.employee_id}>
                    <TD>
                      {r.report_id ? <Link href={`/weekly-report/${r.report_id}`} className="font-medium hover:underline">{r.employee_name}</Link> : <span className="font-medium">{r.employee_name}</span>}
                    </TD>
                    <TD>
                      <span className="flex flex-wrap items-center gap-1.5">
                        <StateBadge state={r.state} />
                        {r.need_help && <Badge variant="warning"><HandHelping className="size-3" aria-hidden /> Needs help</Badge>}
                        {r.blocked > 0 && <Badge variant="destructive">{r.blocked} blocked</Badge>}
                      </span>
                    </TD>
                    <TD className="max-w-64 text-sm text-muted-foreground">{r.projects.join(", ") || "—"}</TD>
                    <TD className="text-right"><Rating value={r.week_rating} /></TD>
                    <TD className="text-right">{r.report_id && !r.manager_rating ? <Badge variant="outline">To review</Badge> : <Rating value={r.manager_rating} />}</TD>
                    <TD className="text-right tabular">{r.comments ? <span className="inline-flex items-center gap-1"><MessageSquare className="size-3.5" aria-hidden />{r.comments}</span> : "—"}</TD>
                    <TD className="text-right">
                      <Button variant="ghost" size="sm" asChild><Link href={`/weekly-report/people/${r.employee_id}`}><ChartLine /> Progress</Link></Button>
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </CardContent>
        </Card>
      )}
    </>
  );
}

export default function TeamReportsPage() {
  return (
    <Suspense fallback={<TableSkeleton />}>
      <Team />
    </Suspense>
  );
}
