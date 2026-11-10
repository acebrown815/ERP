/**
 * The Overview report's findings: what happened last month and what needs attention, as plain sentences, each
 * linking to the report with the detail. Pure, so it is tested on its own (overview.test.ts).
 */

import { formatAmount } from "@/lib/money";

export type Tone = "good" | "bad" | "info";
export type Finding = { tone: Tone; text: string; href: string; link: string };

type Month = {
  label: string;
  in_progress?: boolean;
  income: string;
  expenses: string;
  salary_paid: string;
  profit: string;
  margin_pct?: string | null;
};
type Runway = {
  cash_now: string;
  months_net?: string | null;
  net_burn: string;
  basis_periods: number;
};
type Customer = { party_name: string; by_period: string[]; status: string; days_since_last?: number | null };
type Customers = {
  periods: { label: string; in_progress: boolean }[];
  rows: Customer[];
  concentration: { top1_pct?: string | null };
  lapsing_days: number;
};
type TrendRow = { category_name?: string | null; account_name?: string | null; change?: string | null };
type Trends = { periods: { label: string }[]; compare: number[]; categories: TrendRow[] };
type Project = { name: string; status: string; lapsed?: boolean | null };

export type OverviewInput = {
  base: string;
  months: Month[]; // oldest first, the company's salary periods
  runway?: Runway;
  customers?: Customers;
  expenses?: Trends;
  projects?: Project[];
  salaryOwed?: string;
  watchlist?: { severity: string }[];
};

const n = (v: string | null | undefined) => Number(v ?? 0);
const money = (v: number | string, base: string) => `${formatAmount(typeof v === "number" ? v.toFixed(2) : v)} ${base}`;
const pctChange = (now: number, before: number) => (before ? ((now - before) / Math.abs(before)) * 100 : null);
const names = (xs: string[]) => (xs.length <= 3 ? xs.join(", ") : `${xs.slice(0, 3).join(", ")} and ${xs.length - 3} more`);

/** The last two finished months, newest second: what "last month" compares. */
export function lastTwo(months: Month[]): { last?: Month; before?: Month; current?: Month } {
  const done = months.filter((m) => !m.in_progress);
  return { last: done.at(-1), before: done.at(-2), current: months.find((m) => m.in_progress) };
}

export function overviewFindings(d: OverviewInput): Finding[] {
  const out: Finding[] = [];
  const watch = d.watchlist ?? [];
  const serious = watch.filter((f) => f.severity === "high").length;
  if (watch.length) {
    out.push({
      tone: serious ? "bad" : "info",
      text: `${watch.length} ${watch.length === 1 ? "thing has" : "things have"} left their usual pattern${serious ? `, ${serious} of them serious` : ""}: employees, customers or projects that stopped or dropped, and unusual payments.`,
      href: "/reports/watchlist",
      link: "Watchlist",
    });
  }
  const { last, before, current } = lastTwo(d.months);
  const monthly = { href: "/reports/monthly", link: "Monthly summary" };

  if (last) {
    const change = before ? pctChange(n(last.income), n(before.income)) : null;
    out.push({
      ...monthly,
      tone: change === null || Math.abs(change) < 1 ? "info" : change > 0 ? "good" : "bad",
      text:
        change === null || !before
          ? `Income in ${last.label} was ${money(last.income, d.base)}.`
          : Math.abs(change) < 1
            ? `Income in ${last.label} was ${money(last.income, d.base)}, about the same as ${before.label}.`
            : `Income in ${last.label} was ${money(last.income, d.base)}, ${change > 0 ? "up" : "down"} ${Math.abs(change).toFixed(0)}% from ${before.label}.`,
    });
    out.push({
      ...monthly,
      tone: n(last.profit) < 0 ? "bad" : "info",
      text:
        n(last.profit) < 0
          ? `${last.label} made a loss of ${money(-n(last.profit), d.base)}: expenses and salary paid were more than income.`
          : `Profit in ${last.label} was ${money(last.profit, d.base)}${last.margin_pct ? `, ${last.margin_pct}% of income` : ""}.`,
    });
  }

  // Which customer moved income most between the same two months.
  const c = d.customers;
  if (c && last && before) {
    const done = c.periods.map((p, i) => ({ p, i })).filter((x) => !x.p.in_progress);
    const [a, b] = [done.at(-2), done.at(-1)];
    if (a && b) {
      const moved = c.rows
        .map((r) => ({ name: r.party_name, diff: n(r.by_period[b.i]) - n(r.by_period[a.i]) }))
        .filter((x) => x.diff !== 0)
        .sort((x, y) => Math.abs(y.diff) - Math.abs(x.diff))[0];
      if (moved) {
        out.push({
          tone: moved.diff > 0 ? "good" : "bad",
          text: `Biggest change in income: ${moved.name} paid ${money(Math.abs(moved.diff), d.base)} ${moved.diff > 0 ? "more" : "less"} in ${b.p.label} than in ${a.p.label}.`,
          href: "/reports/customers",
          link: "Customer analysis",
        });
      }
    }
  }

  // Which cost moved most.
  const e = d.expenses;
  if (e && e.compare.length === 2) {
    const moved = e.categories
      .filter((r) => n(r.change) !== 0)
      .sort((x, y) => Math.abs(n(y.change)) - Math.abs(n(x.change)))[0];
    if (moved) {
      const [older, newer] = e.compare.map((i) => e.periods[i]?.label);
      out.push({
        tone: n(moved.change) > 0 ? "bad" : "good",
        text: `Biggest change in costs: ${moved.category_name ?? moved.account_name ?? "One category"} went ${n(moved.change) > 0 ? "up" : "down"} by ${money(Math.abs(n(moved.change)), d.base)} in ${newer} compared with ${older}.`,
        href: "/reports/trends",
        link: "Expense trends",
      });
    }
  }

  if (current) {
    out.push({
      ...monthly,
      tone: "info",
      text: `${current.label} so far: ${money(current.income, d.base)} in, ${money(n(current.expenses) + n(current.salary_paid), d.base)} out.`,
    });
  }

  const r = d.runway;
  if (r) {
    const flow = { href: "/reports/cash-flow", link: "Cash flow & runway" };
    if (n(r.cash_now) <= 0) {
      out.push({
        ...flow,
        tone: "bad",
        text: `Your accounts add up to ${money(r.cash_now, d.base)}. The balances held before you started using the system are probably missing: enter them as an opening balance.`,
      });
    } else if (r.months_net) {
      out.push({
        ...flow,
        tone: n(r.months_net) < 6 ? "bad" : "info",
        text: `You hold ${money(r.cash_now, d.base)}. At the pace of the last ${r.basis_periods} full months, more goes out than comes in, so that lasts about ${r.months_net} months.`,
      });
    } else if (r.basis_periods > 0) {
      out.push({ ...flow, tone: "good", text: `You hold ${money(r.cash_now, d.base)}, and more is coming in than going out.` });
    }
  }

  if (c) {
    const top = n(c.concentration.top1_pct);
    if (top >= 40) {
      out.push({
        tone: top > 50 ? "bad" : "info",
        text: `${c.concentration.top1_pct}% of your income comes from one customer${top > 50 ? ": losing them would hurt" : ""}.`,
        href: "/reports/customers",
        link: "Customer analysis",
      });
    }
    const quiet = c.rows.filter((x) => x.status === "lapsing" || x.status === "lapsed");
    if (quiet.length) {
      out.push({
        tone: "bad",
        text: `${quiet.length === 1 ? "1 customer hasn't" : `${quiet.length} customers haven't`} paid in ${c.lapsing_days}+ days: ${names(quiet.map((x) => x.party_name))}.`,
        href: "/reports/customers",
        link: "Customer analysis",
      });
    }
  }

  const lapsed = (d.projects ?? []).filter((p) => p.lapsed);
  if (lapsed.length) {
    out.push({
      tone: "bad",
      text: `${lapsed.length === 1 ? "1 active project has" : `${lapsed.length} active projects have`} had no income for 3 months: ${names(lapsed.map((p) => p.name))}.`,
      href: "/projects/financials",
      link: "Project financials",
    });
  }

  if (n(d.salaryOwed) > 0) {
    out.push({
      tone: "info",
      text: `${money(d.salaryOwed!, d.base)} of salary has been earned but not paid yet.`,
      href: "/employees/salary",
      link: "Salary",
    });
  }
  return out;
}
