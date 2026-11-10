"use client";

import { useQuery } from "@tanstack/react-query";
import { Briefcase, Building2, Siren, UserRound } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { StatTile } from "@/components/charts/charts";
import { PageHeader } from "@/components/erp/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/erp/states";
import { Checkbox } from "@/components/ui/input";
import { Badge, Card, CardContent, Label } from "@/components/ui/misc";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatAmount } from "@/lib/money";
import type { Watchlist, WatchFlag } from "@/lib/types";

type Pattern = Watchlist["customers"][number];
import { cn, formatDate } from "@/lib/utils";

type Kind = WatchFlag["kind"];

const KINDS: { key: Kind; label: string; icon: typeof UserRound }[] = [
  { key: "employee", label: "Employees", icon: UserRound },
  { key: "customer", label: "Customers", icon: Building2 },
  { key: "project", label: "Projects", icon: Briefcase },
  { key: "incident", label: "Incidents", icon: Siren },
];

const SEVERITY = {
  high: { label: "Serious", variant: "destructive" },
  medium: { label: "Worth a look", variant: "warning" },
  low: { label: "Minor", variant: "muted" },
} as const;

export default function WatchlistPage() {
  const q = useQuery({ queryKey: ["report-watchlist"], queryFn: () => api.get<Watchlist>("/reports/watchlist") });
  const [kind, setKind] = useState<Kind | null>(null);
  const [seriousOnly, setSeriousOnly] = useState(false);
  const [tab, setTab] = useState<"findings" | "customers" | "projects">("findings");
  const w = q.data;
  const base = w?.base_currency ?? "";
  const flags = (w?.flags ?? []).filter((f) => (!kind || f.kind === kind) && (!seriousOnly || f.severity === "high"));
  const count = (k: Kind) => w?.flags.filter((f) => f.kind === k).length ?? 0;
  const serious = (k: Kind) => w?.flags.filter((f) => f.kind === k && f.severity === "high").length ?? 0;

  return (
    <>
      <PageHeader
        title="Watchlist"
        description={
          <>
            Employees, customers and projects that left their usual pattern or perform poorly, and sudden incidents. Each is compared with its own usual
            level, so small customers and new people aren&apos;t flagged for being small.
            {w && (
              <span className="mt-1 block text-xs">
                Up to today: now = the last {w.window_days} days ({formatDate(w.now_from)} – {formatDate(w.now_to)}); usual = the average {w.window_days} days
                over the six months before ({formatDate(w.usual_from)} – {formatDate(w.usual_to)}). Customers who haven&apos;t paid for 90 days are no
                longer watched. Salary checks use the last finished salary periods, because salary is calculated per period.
              </span>
            )}
          </>
        }
      />
      {q.isError ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : !w ? <TableSkeleton /> : (
        <>
          <div role="tablist" aria-label="Show" className="mb-4 flex w-fit gap-1 rounded-lg border bg-card p-1">
            {([["findings", `Findings (${w.flags.length})`], ["customers", `Customers (${w.customers.length})`], ["projects", `Projects (${w.projects.length})`]] as const).map(([k, text]) => (
              <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
                className={cn("rounded-md px-3 py-1.5 text-sm", tab === k ? "bg-accent font-medium text-accent-foreground" : "text-muted-foreground hover:text-foreground")}>
                {text}
              </button>
            ))}
          </div>
          {tab === "customers" && (
            <PatternTable rows={w.customers} base={base} who="Customer"
              note="Every customer who paid in the last 90 days, most worrying first. Gaps are days between payments; usual is their history, recent the last 3 payments." />
          )}
          {tab === "projects" && (
            <PatternTable rows={w.projects} base={base} who="Project" note="Every active project with payments, most worrying first." />
          )}
          {tab === "findings" && (
          <>
          <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {KINDS.map((k) => (
              <button
                key={k.key}
                type="button"
                aria-pressed={kind === k.key}
                onClick={() => setKind(kind === k.key ? null : k.key)}
                className={cn("rounded-lg text-left ring-primary transition-shadow focus-visible:outline-none focus-visible:ring-2", kind === k.key && "ring-2")}
              >
                <StatTile
                  label={k.label}
                  value={String(count(k.key))}
                  tone={serious(k.key) ? "bad" : undefined}
                  hint={count(k.key) === 0 ? "Nothing unusual" : serious(k.key) ? `${serious(k.key)} serious` : "None serious"}
                />
              </button>
            ))}
          </div>

          <div className="mb-4 flex flex-wrap items-center gap-4 text-sm">
            <span className="text-muted-foreground">
              {kind ? `Showing ${KINDS.find((k) => k.key === kind)!.label.toLowerCase()}. ` : ""}
              {flags.length} of {w.flags.length}
            </span>
            {kind && <button type="button" className="text-primary hover:underline" onClick={() => setKind(null)}>Show all</button>}
            <div className="flex items-center gap-2">
              <Checkbox id="serious" checked={seriousOnly} onChange={(e) => setSeriousOnly(e.target.checked)} />
              <Label htmlFor="serious" className="font-normal">Serious only</Label>
            </div>
          </div>

          {flags.length === 0 ? (
            <EmptyState title="Nothing unusual" description={w.flags.length ? "Nothing matches these filters." : "Everyone and everything is within their usual range."} />
          ) : (
            <ul className="flex flex-col gap-3">
              {flags.map((f, i) => {
                const k = KINDS.find((x) => x.key === f.kind)!;
                const s = SEVERITY[f.severity];
                return (
                  <li key={i}>
                    <Card>
                      <CardContent className="flex flex-col gap-3 py-4 sm:flex-row sm:items-start">
                        <k.icon className="mt-0.5 size-5 shrink-0 text-muted-foreground" aria-label={k.label} />
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-medium">{f.subject}</span>
                            <span className="text-muted-foreground">·</span>
                            <span>{f.title}</span>
                            <Badge variant={s.variant}>{s.label}</Badge>
                          </div>
                          <p className="mt-1 text-sm text-muted-foreground">{f.detail}</p>
                        </div>
                        {(f.usual != null || f.now != null) && (
                          <dl className="grid shrink-0 grid-cols-2 gap-x-4 text-right text-sm sm:w-56">
                            <dt className="text-xs text-muted-foreground">Usual</dt>
                            <dt className="text-xs text-muted-foreground">Now</dt>
                            <dd className="tabular">{f.usual != null ? (inDays(f.code) ? `${Math.round(Number(f.usual))}` : formatAmount(f.usual)) : "—"}</dd>
                            <dd className={cn("tabular font-medium", f.severity === "high" && "text-destructive")}>{f.now != null ? (inDays(f.code) ? `${Math.round(Number(f.now))}` : formatAmount(f.now)) : "—"}</dd>
                            <dd className="col-span-2 text-xs text-muted-foreground">{inDays(f.code) ? "days between payments" : base}</dd>
                          </dl>
                        )}
                        <Link href={f.href} className="shrink-0 self-start whitespace-nowrap text-sm text-primary hover:underline">Open →</Link>
                      </CardContent>
                    </Card>
                  </li>
                );
              })}
            </ul>
          )}
          </>
          )}
        </>
      )}
    </>
  );
}

/** Findings whose usual and now are days between payments, not money. */
const inDays = (code: string) => code === "slowing" || code === "faster";

const STATUS: Record<string, { label: string; variant: "destructive" | "warning" | "muted" | "success" | "outline" }> = {
  lapsed: { label: "No income for 3 months", variant: "destructive" },
  late: { label: "Late", variant: "destructive" },
  slowing: { label: "Paying less often", variant: "warning" },
  dropping: { label: "Paying less", variant: "warning" },
  smaller: { label: "Smaller payments", variant: "warning" },
  small_payment: { label: "Small last payment", variant: "muted" },
  larger: { label: "Larger payments", variant: "muted" },
  faster: { label: "Paying more often", variant: "muted" },
  new: { label: "New", variant: "outline" },
  steady: { label: "Steady", variant: "success" },
};

function PatternTable({ rows, base, who, note }: { rows: Pattern[]; base: string; who: string; note: string }) {
  if (rows.length === 0) return <EmptyState title={`No ${who.toLowerCase()}s to analyse yet`} />;
  const money = (v: string | null | undefined) => (v == null ? "—" : formatAmount(v));
  return (
    <Card className="overflow-x-auto">
      <p className="border-b px-4 py-3 text-sm text-muted-foreground">{note}</p>
      <Table>
        <THead>
          <TR>
            <TH>{who}</TH>
            <TH>Status</TH>
            <TH className="text-right" title="Days with a payment">Payments</TH>
            <TH className="text-right" title="Days between payments: usual, and the last 3">Gap (days)</TH>
            <TH className="text-right" title="Usual payment, and the last 3">Payment ({base})</TH>
            <TH className="text-right" title="Received in the last 90 days, and the change from the 90 days before">Last 90 days</TH>
            <TH>Last paid</TH>
            <TH>Next expected</TH>
          </TR>
        </THead>
        <TBody>
          {rows.map((r) => {
            const st = STATUS[r.status] ?? { label: r.status, variant: "muted" as const };
            return (
              <TR key={r.subject_id}>
                <TD><Link href={r.href} className="font-medium hover:underline">{r.name}</Link></TD>
                <TD><Badge variant={st.variant}>{st.label}</Badge></TD>
                <TD className="tabular text-right">{r.payments}</TD>
                <TD className="tabular whitespace-nowrap text-right">
                  {r.usual_gap_days ?? "—"}
                  {r.recent_gap_days != null && r.recent_gap_days !== r.usual_gap_days && <span className="text-muted-foreground"> → {r.recent_gap_days}</span>}
                </TD>
                <TD className="tabular whitespace-nowrap text-right">
                  {money(r.usual_amount)}
                  {r.recent_amount != null && r.recent_amount !== r.usual_amount && <span className="text-muted-foreground"> → {money(r.recent_amount)}</span>}
                </TD>
                <TD className="tabular whitespace-nowrap text-right">
                  {money(r.last_90)}
                  {r.change_pct != null && (
                    <span className={cn("ml-1 text-xs", Number(r.change_pct) < 0 ? "text-destructive" : "text-success")}>
                      {Number(r.change_pct) > 0 ? "+" : ""}{r.change_pct}%
                    </span>
                  )}
                </TD>
                <TD className="whitespace-nowrap">{formatDate(r.last_payment)}</TD>
                <TD className={cn("whitespace-nowrap", r.days_late > 0 && "font-medium text-destructive")}>
                  {r.next_expected ? formatDate(r.next_expected) : "—"}
                  {r.days_late > 0 && <span className="block text-xs">{r.days_late} days late</span>}
                </TD>
              </TR>
            );
          })}
        </TBody>
      </Table>
    </Card>
  );
}
