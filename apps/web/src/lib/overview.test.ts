import { describe, expect, it } from "vitest";

import { lastTwo, overviewFindings, type OverviewInput } from "@/lib/overview";

const month = (label: string, income: string, profit: string, extra: Partial<OverviewInput["months"][number]> = {}) => ({
  label,
  income,
  expenses: "0",
  salary_paid: "0",
  profit,
  ...extra,
});

const MONTHS = [
  month("Sep 2026", "10000.00", "4000.00"),
  month("Oct 2026", "8000.00", "2000.00", { margin_pct: "25.0" }),
  month("Nov 2026", "3000.00", "1000.00", { in_progress: true, expenses: "500.00", salary_paid: "1500.00" }),
];

const texts = (d: OverviewInput) => overviewFindings(d).map((f) => f.text);

describe("overviewFindings", () => {
  it("compares the last two finished months, not the one in progress", () => {
    expect(lastTwo(MONTHS).last?.label).toBe("Oct 2026");
    const t = texts({ base: "USD", months: MONTHS });
    expect(t[0]).toBe("Income in Oct 2026 was 8,000.00 USD, down 20% from Sep 2026.");
    expect(t[1]).toBe("Profit in Oct 2026 was 2,000.00 USD, 25.0% of income.");
    expect(t).toContain("Nov 2026 so far: 3,000.00 USD in, 2,000.00 USD out.");
  });

  it("calls a loss a loss", () => {
    const f = overviewFindings({ base: "USD", months: [month("Oct 2026", "100.00", "-50.00")] });
    expect(f[1]).toMatchObject({ tone: "bad", text: expect.stringContaining("made a loss of 50.00 USD") });
  });

  it("names the customer behind the change in income", () => {
    const t = texts({
      base: "USD",
      months: MONTHS,
      customers: {
        periods: [{ label: "Sep 2026", in_progress: false }, { label: "Oct 2026", in_progress: false }, { label: "Nov 2026", in_progress: true }],
        rows: [
          { party_name: "Steady Co", by_period: ["5000", "5000", "0"], status: "active" },
          { party_name: "ABC", by_period: ["5000", "3000", "0"], status: "active" },
        ],
        concentration: { top1_pct: "55.0" },
        lapsing_days: 60,
      },
    });
    expect(t).toContain("Biggest change in income: ABC paid 2,000.00 USD less in Oct 2026 than in Sep 2026.");
    expect(t).toContain("55.0% of your income comes from one customer: losing them would hurt.");
  });

  it("warns about cash, quiet customers and lapsed projects only when there is something to say", () => {
    const quiet = texts({
      base: "USD",
      months: [],
      runway: { cash_now: "12000.00", months_net: "4.0", net_burn: "3000.00", basis_periods: 3 },
      customers: {
        periods: [],
        rows: [{ party_name: "Old Co", by_period: [], status: "lapsing", days_since_last: 70 }],
        concentration: { top1_pct: "20.0" },
        lapsing_days: 60,
      },
      projects: [{ name: "Website", status: "active", lapsed: true }, { name: "App", status: "active", lapsed: false }],
      salaryOwed: "0",
    });
    expect(quiet).toEqual([
      "You hold 12,000.00 USD. At the pace of the last 3 full months, more goes out than comes in, so that lasts about 4.0 months.",
      "1 customer hasn't paid in 60+ days: Old Co.",
      "1 active project has had no income for 3 months: Website.",
    ]);
  });

  it("explains a negative cash total instead of a runway", () => {
    const f = overviewFindings({ base: "USD", months: [], runway: { cash_now: "-200.00", net_burn: "0", basis_periods: 2 } });
    expect(f[0]!.text).toContain("opening balance");
  });
});

describe("watchlist on the overview", () => {
  it("leads with what the watchlist found", () => {
    const f = overviewFindings({ base: "USD", months: [], watchlist: [{ severity: "high" }, { severity: "low" }] });
    expect(f[0]).toMatchObject({ tone: "bad", href: "/reports/watchlist" });
    expect(f[0]!.text).toMatch(/^2 things have left their usual pattern, 1 of them serious/);
  });
});
