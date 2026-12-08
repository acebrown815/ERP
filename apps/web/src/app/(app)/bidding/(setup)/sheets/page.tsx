"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, CircleX, Download, RefreshCw } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { toast } from "sonner";

import { ConnectionSettings } from "@/components/bidding/connections";
import { ProfileNamesEditor } from "@/components/bidding/employee-view";
import { PageHeader } from "@/components/erp/page-header";
import { ErrorState, TableSkeleton } from "@/components/erp/states";
import { download, templateCsv } from "@/components/platform-bids/shared";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { SortTH, useSort } from "@/components/ui/sort";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import type { SourceState, Sources } from "@/lib/bidding";
import type { BidSheetTab, PlatformBidOptions } from "@/lib/types";
import { formatDate, formatDateTime } from "@/lib/utils";

function SourceCard({ title, state, env, children }: { title: string; state: SourceState; env: string; children: ReactNode }) {
  const Icon = !state.configured ? CircleAlert : state.error ? CircleX : CircleCheck;
  const tone = !state.configured ? "text-warning" : state.error ? "text-destructive" : "text-success";
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2"><Icon className={`size-4 ${tone}`} aria-hidden /> {title}</CardTitle>
        <CardDescription>
          {!state.configured ? `Not connected: fill in ${env} above and save.` : state.error ? state.error : `Last read ${formatDateTime(state.fetched_at)}`}
        </CardDescription>
      </CardHeader>
      <CardContent className="text-sm">{children}</CardContent>
    </Card>
  );
}

/** Each tab is someone's (their bidding profile name) on a platform: Job boards for the extension's applications,
 * or a platform such as Upwork for a tab kept with the platform columns, whose rows become that platform's bids. */
function SheetTabs({ tabs }: { tabs: Sources["tabs"] }) {
  const qc = useQueryClient();
  const options = useQuery({ queryKey: ["platform-bids", "options"], queryFn: () => api.get<PlatformBidOptions>("/platform-bids/options") });
  const assigned = useQuery({
    queryKey: ["platform-bids", "sheet-tabs"],
    queryFn: () => api.get<BidSheetTab[]>("/platform-bids/sheet-tabs"),
    // A tab just set to a platform waits for the next read of the sheet (minutes for a large one): check back.
    refetchInterval: (q) => (q.state.data?.some((t) => !t.last_synced_at) ? 5000 : false),
  });
  const assign = useMutation({
    mutationFn: ({ tab, platform }: { tab: string; platform: string }) =>
      api.put<BidSheetTab[]>("/platform-bids/sheet-tabs", { tab_name: tab, platform_id: platform === options.data?.job_boards_id ? null : platform }),
    onSuccess: (rows, { tab }) => {
      qc.setQueryData(["platform-bids", "sheet-tabs"], rows);
      qc.invalidateQueries({ queryKey: ["bidding"] });
      qc.invalidateQueries({ queryKey: ["platform-bids"], predicate: (q) => q.queryKey[1] !== "sheet-tabs" });
      const row = rows.find((r) => r.tab_name === tab);
      toast.success(
        row
          ? `${tab} will be read as ${row.platform_name} bids. The sheet is being read again; this can take a few minutes.`
          : `${tab} is read as job-board applications again.`,
      );
    },
    onError: (err) => toast.error(err instanceof ApiError ? err.message : "Could not save"),
  });
  const o = options.data;
  const byTab = new Map((assigned.data ?? []).map((a) => [a.tab_name.trim().toLowerCase(), a]));
  const table = useSort(tabs, {
    tab: (t) => t.name,
    employee: (t) => t.employee_name,
    platform: (t) => {
      const id = byTab.get(t.name.trim().toLowerCase())?.platform_id ?? o?.job_boards_id;
      return o?.platforms.find((p) => p.id === id)?.name;
    },
    rows: (t) => t.applied,
    last: (t) => t.last_date,
  });
  const missing = (assigned.data ?? []).filter((a) => !tabs.some((t) => t.name.trim().toLowerCase() === a.tab_name.trim().toLowerCase()));
  return (
    <Card className="overflow-x-auto">
      <CardHeader>
        <CardTitle>Tabs in the bids sheet</CardTitle>
        <CardDescription>
          A tab is a person&apos;s (their bidding profile name) on a platform. <strong>Job boards</strong>: the extension&apos;s applications. Another platform: a tab
          kept with the platform columns, whose rows become that platform&apos;s bids on All Bids. Only <strong>Date</strong>, <strong>Title</strong> and{" "}
          <strong>Link</strong> need filling in; the other columns are optional and can be left out.{" "}
          {o && (
            <button type="button" className="inline-flex items-center gap-1 text-primary hover:underline" onClick={() => download("platform-tab-template.csv", templateCsv(o.tab_columns))}>
              <Download className="size-3.5" aria-hidden /> Platform tab columns
            </button>
          )}
        </CardDescription>
      </CardHeader>
      <Table>
        <THead>
          <TR>
            <SortTH sort={table.head("tab")}>Tab</SortTH>
            <SortTH sort={table.head("employee")}>Employee</SortTH>
            <SortTH sort={table.head("platform")}>Platform</SortTH>
            <SortTH sort={table.head("rows")} className="text-right">Rows</SortTH>
            <SortTH sort={table.head("last")}>Last bid</SortTH>
          </TR>
        </THead>
        <TBody>
          {table.rows.map((t) => {
            const a = byTab.get(t.name.trim().toLowerCase());
            return (
              <TR key={t.name}>
                <TD className="font-medium">{t.name}</TD>
                <TD>{t.employee_id ? <Link href={`/bidding/employee?id=${t.employee_id}`} className="hover:underline">{t.employee_name}</Link> : <Badge variant="warning">Unclaimed</Badge>}</TD>
                <TD className="min-w-48">
                  {o ? (
                    <Select aria-label={`Platform of ${t.name}`} className="h-8 text-xs" value={a?.platform_id ?? o.job_boards_id}
                      disabled={assign.isPending} onChange={(e) => assign.mutate({ tab: t.name, platform: e.target.value })}>
                      {o.platforms.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                    </Select>
                  ) : "…"}
                  {a?.last_result && <p className="mt-1 max-w-72 text-xs text-muted-foreground">{a.last_result}</p>}
                </TD>
                <TD className="tabular text-right">{t.applied}</TD>
                <TD className="text-muted-foreground">{t.last_date ? formatDate(t.last_date) : "—"}</TD>
              </TR>
            );
          })}
          {missing.map((a) => (
            <TR key={a.tab_name}>
              <TD className="font-medium text-muted-foreground">{a.tab_name}</TD>
              <TD colSpan={4} className="text-xs text-muted-foreground">
                Set to {a.platform_name}, but not in the bids sheet now.{" "}
                <button type="button" className="text-primary hover:underline" onClick={() => o && assign.mutate({ tab: a.tab_name, platform: o.job_boards_id })}>Forget it</button>
              </TD>
            </TR>
          ))}
        </TBody>
      </Table>
    </Card>
  );
}

export default function BiddingSheetsPage() {
  const qc = useQueryClient();
  const sources = useQuery({ queryKey: ["bidding", "sources"], queryFn: () => api.get<Sources>("/bidding/sources") });
  const refresh = useMutation({
    mutationFn: () => api.get<Sources>("/bidding/sources", { refresh: true }),
    onSuccess: (data) => {
      qc.setQueryData(["bidding", "sources"], data);
      qc.invalidateQueries({ queryKey: ["bidding"] });
    },
    onError: () => toast.error("Could not refresh"),
  });
  const s = sources.data;

  return (
    <>
      <PageHeader
        title="Bidding sheets"
        description={
          <>
            The ERP reads two Google Sheets through their Apps Script web apps. Each employee&apos;s bidding profile names must match their tabs in the bids sheet (the extension&apos;s Sheet Tab Name); one employee can have several. A tab is read as job-board applications, or, set to a platform such as Upwork, as that platform&apos;s bids.
          </>
        }
        actions={<Button variant="outline" loading={refresh.isPending} onClick={() => refresh.mutate()}>{!refresh.isPending && <RefreshCw />} Read sheets now</Button>}
      />
      <h2 className="mb-3 text-lg font-semibold">Connections</h2>
      <ConnectionSettings />
      <h2 className="mb-3 text-lg font-semibold">Status</h2>
      {sources.isError ? <ErrorState error={sources.error} onRetry={() => sources.refetch()} /> : !s ? <TableSkeleton /> : (
        <>
          <div className="mb-6 grid gap-6 lg:grid-cols-2">
            <SourceCard title="Bids sheet (BidExtension)" state={s.data.bids} env="the web app URL and shared secret">
              {s.tabs.length} tabs · {s.tabs.reduce((n, t) => n + t.applied, 0)} applied
              {s.unclaimed_tabs.length > 0 && <p className="mt-1 text-warning">Not linked to anyone: {s.unclaimed_tabs.join(", ")}</p>}
            </SourceCard>
            <SourceCard title="Job list (job-scraper)" state={s.data.jobs} env="the web app URL and token">
              {s.data.jobs.origin === "database" && (
                <p className="mb-1">
                  Read from the database: the ERP&apos;s <Link href="/bidding/scraper" className="text-primary hover:underline">job scraper</Link> saves the jobs there and writes them to this sheet too.
                </p>
              )}
              {s.job_tabs.map((t) => `${t.name} (${t.rows})`).join(" · ") || "No tabs read"}
              {s.data.job_list_from && <p className="mt-1 text-muted-foreground">Oldest job still in the list: {formatDate(s.data.job_list_from)}</p>}
            </SourceCard>
          </div>
          <p className="mb-6 text-xs text-muted-foreground">Pages reuse what was read for {Math.round(s.cache_seconds / 60)} minutes, or until someone clicks Refresh.</p>

          <div className="grid gap-6 xl:grid-cols-2">
            <SheetTabs tabs={s.tabs} />
            <Card className="overflow-x-auto">
              <CardHeader>
                <CardTitle>Bidding profile names</CardTitle>
                <CardDescription>One employee can have several; their bids are added together on the Bidding pages. Employees can also set their own on My Bidding → Profile.</CardDescription>
              </CardHeader>
              <Table>
                <THead><TR><TH>Employee</TH><TH>Profile names</TH></TR></THead>
                <TBody>
                  {s.employees.map((p) => (
                    <TR key={p.employee_id}>
                      <TD className="align-top font-medium">{p.name}</TD>
                      <TD>
                        <ProfileNamesEditor
                          compact
                          employeeId={p.employee_id}
                          employeeName={p.name}
                          names={p.profile_names}
                          available={s.unclaimed_tabs}
                          missing={s.profiles_without_tab.find((x) => x.employee_id === p.employee_id)?.profile_names}
                          path={`/bidding/employees/${p.employee_id}/profile`}
                        />
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </Card>
          </div>
        </>
      )}
    </>
  );
}
