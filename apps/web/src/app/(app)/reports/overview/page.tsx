"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Info } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { num, PeriodChart, SERIES, StatTile } from "@/components/charts/charts";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { CompanyBriefView } from "@/components/reports/company-brief";
import { Basis, shortLabel } from "@/components/reports/shared";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { formatAmount, sign, sum } from "@/lib/money";
import { overviewFindings, type Tone } from "@/lib/overview";
import { useCan } from "@/lib/session";
import type { CashFlow, CompanyDashboard, CustomerAnalysis, GroupDashboard, MonthlySummary, Page, ProjectFinancials, Trends, Watchlist } from "@/lib/types";
import { cn } from "@/lib/utils";

const TONE: Record<Tone, { icon: typeof Info; className: string; label: string }> = {
  good: { icon: CheckCircle2, className: "text-success", label: "Good" },
  bad: { icon: AlertTriangle, className: "text-warning", label: "Needs attention" },
  info: { icon: Info, className: "text-muted-foreground", label: "For information" },
};

/** A tile's hint that opens the report with the detail. */
function TileLink({ href, children }: { href: string; children: React.ReactNode }) {
  return <Link href={href} className="hover:text-foreground hover:underline">{children} →</Link>;
}

const VIEWS = [
  { key: "numbers", label: "Overview" },
  { key: "brief", label: "Company Brief", groupLabel: "Group Brief" },
] as const;
type View = (typeof VIEWS)[number]["key"];

const DESCRIPTION = {
  companyBrief: "Each week the AI reads the company's money, the cash forecast, customers, bids, the Watchlist and the weekly reports, and writes what changed, the risks and this week's actions. Each point links to the page it rests on. People are sent to the AI as labels, never by name.",
  groupBrief: "Each week the AI reads your group's money, its people, projects, customers, bids, Watchlist findings and weekly reports, and writes what changed, the risks and your actions for the week. Only your group's figures, never the company's. Each point links to the page it rests on. People are sent to the AI as labels, never by name.",
};

export default function OverviewPage() {
  return (
    <Suspense>
      <Overview />
    </Suspense>
  );
}

/** The numbers, or the weekly AI Company Brief (?view=brief, where its notifications link). */
function Overview() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  // Finance and admins see the company and its Company Brief; a department manager sees their group and its Group
  // Brief (reporting/brief.py).
  const company = useCan()("reports.financial");
  const view: View = params.get("view") === "brief" ? "brief" : "numbers";
  const show = (v: View) => router.replace(v === "numbers" ? pathname : `${pathname}?view=${v}`, { scroll: false });
  return (
    <>
      <PageHeader
        title="Overview"
        description={view === "brief" ? (company ? DESCRIPTION.companyBrief : DESCRIPTION.groupBrief) : !company ? <>How your group is doing: you and the people in the departments you manage. Each line links to the report with the detail.<Basis kind="periods" /></> : <>How the company is doing, in a few numbers and sentences. Each one links to the report with the detail.<Basis kind="periods" /></>}
        actions={
          <div className="flex gap-1 rounded-md border p-0.5 text-sm" role="radiogroup" aria-label="Show">
            {VIEWS.map((v) => (
              <button key={v.key} type="button" role="radio" aria-checked={view === v.key} onClick={() => show(v.key)}
                className={cn("rounded px-3 py-1", view === v.key ? "bg-accent font-medium text-accent-foreground" : "text-muted-foreground")}>
                {!company && "groupLabel" in v ? v.groupLabel : v.label}
              </button>
            ))}
          </div>
        }
      />
      {view === "brief" ? <CompanyBriefView group={!company} /> : !company ? <GroupNumbers /> : <Numbers />}
    </>
  );
}

function Numbers() {
  // The detailed reports this page summarises; each finding links back to one of them.
  const months = useQuery({ queryKey: ["report-monthly", "all", { employeeIds: [], unassigned: false }], queryFn: () => api.get<MonthlySummary>("/reports/monthly-summary", { periods: 0 }) });
  const cash = useQuery({ queryKey: ["overview", "cash-flow"], queryFn: () => api.get<CashFlow>("/reports/cash-flow", { periods: 12 }) });
  const customers = useQuery({ queryKey: ["overview", "customers"], queryFn: () => api.get<CustomerAnalysis>("/reports/customers", { periods: 12 }) });
  const expenses = useQuery({ queryKey: ["overview", "expense-trends"], queryFn: () => api.get<Trends>("/reports/trends", { kind: "expense", periods: 3 }) });
  const projects = useQuery({ queryKey: ["overview", "projects"], queryFn: () => api.get<ProjectFinancials[]>("/reports/project-profitability", { status: "active" }) });
  const dashboard = useQuery({ queryKey: ["dashboard", "company"], queryFn: () => api.get<CompanyDashboard>("/dashboard/company") });
  const watchlist = useQuery({ queryKey: ["report-watchlist"], queryFn: () => api.get<Watchlist>("/reports/watchlist") });
  // Only the count: active staff, hired managers not included.
  const staff = useQuery({
    queryKey: ["overview", "employees"],
    queryFn: () => api.get<Page<unknown>>("/employees", { status: "active", hired: false, page_size: 1 }),
    retry: false,
  });

  const m = months.data;
  const base = m?.base_currency ?? "";
  const rows = m?.rows ?? [];
  const cashNow = cash.data?.runway.cash_now;
  const d = dashboard.data;
  const cust = customers.data;
  const findings = m
    ? overviewFindings({
        base,
        months: rows,
        cashNow,
        customers: customers.data,
        expenses: expenses.data,
        projects: projects.data,
        salaryOwed: dashboard.data?.salary_owed,
        watchlist: watchlist.data?.flags,
      })
    : [];
  const recent = rows.slice(-12);
  const loadingMore = [cash, customers, expenses, projects, dashboard, watchlist].some((q) => q.isLoading);

  return (
    <>
      {months.isError ? <ErrorState error={months.error} onRetry={() => months.refetch()} /> : !m ? <TableSkeleton /> : rows.length === 0 ? (
        <EmptyState title="Nothing to report yet" description="The overview starts once the first salary period has payments in it." />
      ) : (
        <>
          {/* Money, then people and projects. */}
          <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {/* Income and profit are in the chart and the findings below; the tiles add what they don't show. */}
            <StatTile
              label="Cash now"
              value={cashNow !== undefined ? formatAmount(cashNow) : cash.isError ? "—" : undefined}
              unit={base}
              tone={cashNow !== undefined && sign(cashNow) <= 0 ? "bad" : undefined}
              hint="All money accounts at today's rates"
            />
            <StatTile
              label="Active customers"
              value={cust ? String(cust.rows.filter((r) => r.status === "active" || r.status === "new").length) : customers.isError ? "—" : undefined}
              tone={cust && cust.rows.some((r) => r.status === "lapsing") ? "bad" : undefined}
              hint={
                <TileLink href="/reports/parties">
                  {cust
                    ? `Paid in the last ${cust.lapsing_days} days · ${cust.rows.filter((r) => r.status === "new").length} new · ${cust.rows.filter((r) => r.status === "lapsing").length} going quiet`
                    : "Customers who paid recently"}
                </TileLink>
              }
            />
            <StatTile
              label="Active employees"
              value={staff.data ? String(staff.data.total) : staff.isError ? "—" : undefined}
              hint={<TileLink href="/employees">{d ? `${formatAmount(d.salary_projected)} ${base} salary earned this period so far` : "Staff, not hired managers"}</TileLink>}
            />
            <StatTile
              label="Active projects"
              value={d ? String(d.projects_active) : dashboard.isError ? "—" : undefined}
              tone={d && d.at_risk.length > 0 ? "bad" : undefined}
              hint={
                <TileLink href="/projects/financials">
                  {d ? `${d.at_risk.length} at risk · ${d.tasks_overdue} task${d.tasks_overdue === 1 ? "" : "s"} overdue` : "Projects with status Active"}
                </TileLink>
              }
            />
          </div>

          <FindingsAndMonths findings={findings} recent={recent} base={base} loadingMore={loadingMore} />
        </>
      )}
    </>
  );
}

/** What to know, and the months chart: the same for the company and for a group. */
function FindingsAndMonths({ findings, recent, base, loadingMore }: { findings: ReturnType<typeof overviewFindings>; recent: MonthlySummary["rows"]; base: string; loadingMore: boolean }) {
  return (
    <div className="grid gap-6 xl:grid-cols-[3fr_2fr]">
      <Card>
        <CardHeader>
          <CardTitle>What to know</CardTitle>
          <CardDescription>{loadingMore ? "Still reading the other reports…" : "From the reports below, most recent month first."}</CardDescription>
        </CardHeader>
        <CardContent>
          <ul className="flex flex-col divide-y">
            {findings.map((f, i) => {
              const t = TONE[f.tone];
              return (
                <li key={i} className="flex items-start gap-3 py-3 text-sm">
                  <t.icon className={cn("mt-0.5 size-4 shrink-0", t.className)} aria-label={t.label} />
                  <span className="min-w-0 flex-1">{f.text}</span>
                  <Link href={f.href} className="shrink-0 whitespace-nowrap text-xs text-primary hover:underline">{f.link} →</Link>
                </li>
              );
            })}
          </ul>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{recent.length === 1 ? "This month" : `The last ${recent.length} months`}</CardTitle>
          <CardDescription>
            Income, costs and profit. {formatAmount(sum(recent.map((r) => r.income)))} {base} in over {recent.length === 1 ? "this month" : "these months"}.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <PeriodChart
            label="Income, expenses, salary earned and profit per month"
            data={recent.map((r) => ({ label: shortLabel(r.label), income: num(r.income), expenses: num(r.expenses), salary: num(r.salary_calculated), profit: num(r.profit) }))}
            unit={base}
            bars={[
              { key: "income", label: "Income", color: SERIES[0] },
              { key: "expenses", label: "Expenses", color: SERIES[1], stack: "cost" },
              { key: "salary", label: "Salary earned", color: SERIES[2], stack: "cost" },
            ]}
            line={{ key: "profit", label: "Profit", color: SERIES[3] }}
          />
        </CardContent>
      </Card>
    </div>
  );
}

/** A department manager's group: their months, salary owed and projects, from the group dashboard. */
function GroupNumbers() {
  const dashboard = useQuery({ queryKey: ["dashboard", "department"], queryFn: () => api.get<GroupDashboard>("/dashboard/department") });
  const ids = dashboard.data?.members.map((m) => m.employee_id) ?? [];
  const months = useQuery({
    queryKey: ["report-monthly", "group", ids],
    queryFn: () => api.get<MonthlySummary>("/reports/monthly-summary", { periods: 0, employee_ids: ids.join(",") }),
    enabled: ids.length > 0,
  });
  const projects = useQuery({ queryKey: ["overview", "projects"], queryFn: () => api.get<ProjectFinancials[]>("/reports/project-profitability", { status: "active" }) });
  const watchlist = useQuery({ queryKey: ["report-watchlist"], queryFn: () => api.get<Watchlist>("/reports/watchlist") });

  const d = dashboard.data;
  const m = months.data;
  const base = d?.base_currency ?? "";
  const rows = m?.rows ?? [];
  const findings = m ? overviewFindings({ base, months: rows, projects: projects.data, salaryOwed: d?.salary_owed, watchlist: watchlist.data?.flags }) : [];
  const error = dashboard.isError ? dashboard : months.isError ? months : null;
  if (error) return <ErrorState error={error.error} onRetry={() => error.refetch()} />;
  if (!d || !m) return <TableSkeleton />;
  if (rows.length === 0) return <EmptyState title="Nothing to report yet" description="The overview starts once the first salary period has payments for your group." />;
  return (
    <>
      <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile
          label="Contribution this month"
          value={formatAmount(d.contribution)}
          unit={base}
          tone={sign(d.contribution) < 0 ? "bad" : undefined}
          hint={<TileLink href="/dashboard">{`Net revenue ${formatAmount(d.current.net_revenue)} less salary ${formatAmount(d.current.salary)}`}</TileLink>}
        />
        <StatTile
          label="People"
          value={String(d.members.length)}
          hint={<TileLink href="/employees">{d.departments.join(", ") || "You and your members"}</TileLink>}
        />
        <StatTile
          label="Salary owed"
          value={formatAmount(d.salary_owed)}
          unit={base}
          hint={<TileLink href="/employees/salary">Earned and not paid yet</TileLink>}
        />
        <StatTile
          label="Active projects"
          value={String(d.projects_active)}
          tone={d.at_risk.length > 0 ? "bad" : undefined}
          hint={<TileLink href="/projects/financials">{`${d.at_risk.length} at risk · ${d.tasks_overdue} task${d.tasks_overdue === 1 ? "" : "s"} overdue`}</TileLink>}
        />
      </div>
      <FindingsAndMonths findings={findings} recent={rows.slice(-12)} base={base} loadingMore={projects.isLoading || watchlist.isLoading} />
    </>
  );
}
