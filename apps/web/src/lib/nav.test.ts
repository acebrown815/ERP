import { describe, expect, it } from "vitest";

import { canSee, hireMayOpen, MONEY_TABS, NAV } from "./nav";

const HIRE_PERMISSIONS = {
  "projects.read": "project",
  "tasks.manage": "project",
  "tasks.update_own": "project",
  "payments.read_own": "all",
};

const visible = (permissions: Record<string, string>, isHire: boolean) =>
  NAV.flatMap((s) => s.items)
    .filter((i) => canSee(i, permissions, isHire))
    .map((i) => i.href);

describe("screens a hired manager can open", () => {
  it("allows their work, pay and calendar", () => {
    for (const path of ["/dashboard", "/projects", "/projects/abc", "/projects/tasks", "/projects/board", "/accounting/payment-entries", "/accounting/payment-entries/abc", "/calendar/me"]) {
      expect(hireMayOpen(path), path).toBe(true);
    }
  });

  it("sends them away from everything else", () => {
    for (const path of ["/settings/company", "/employees", "/employees/abc", "/me", "/reports/monthly", "/bidding", "/parties/customers", "/calendar/team", "/calendar/company", "/projects/financials", "/accounting/payment-entries/new", "/accounting/chart-of-accounts", "/projectsx"]) {
      expect(hireMayOpen(path), path).toBe(false);
    }
  });
});

describe("menu for a hired manager", () => {
  it("shows only their work, pay and calendar", () => {
    expect(visible(HIRE_PERMISSIONS, true).sort()).toEqual(
      [
        "/accounting/payment-entries",
        "/calendar/me",
        "/dashboard",
        "/projects",
        "/projects/board",
        "/projects/tasks",
        "/projects/timeline",
      ].sort(),
    );
  });

  it("leaves the open pages in place for everyone else", () => {
    const others = visible({}, false);
    expect(others).toContain("/settings/company");
    expect(others).toContain("/calendar/team");
  });

  it("shows the monitoring page to anyone allowed to read it", () => {
    expect(visible({ "hired_managers.read": "own" }, false)).toContain("/employees/hired-managers");
    expect(visible({}, false)).not.toContain("/employees/hired-managers");
  });
});

describe("payment permissions for own records", () => {
  const employee = { "payments.create": "own", "payments.submit": "own", "salary.read": "own" };

  it("shows Payment Entries but not the finance-only payment accounts settings", () => {
    expect(visible(employee, false)).toContain("/accounting/payment-entries");
    // Payment Accounts is a tab of Settings → Finance Setup.
    const tab = (permissions: Record<string, string>) =>
      MONEY_TABS.filter((t) => canSee(t, permissions, false)).map((t) => t.href);
    expect(tab(employee)).not.toContain("/settings/payment-accounts");
    expect(tab({ "payments.create": "all" })).toContain("/settings/payment-accounts");
  });
});

describe("the audit log", () => {
  const hrefs = (permissions: Record<string, string>) => NAV.flatMap((s) => s.items).filter((i) => canSee(i, permissions, false)).map((i) => i.href);

  it("is in an employee's menu (their own entries); System Checks stays with full access", () => {
    expect(hrefs({ "audit.read": "own" })).toContain("/settings/audit-logs");
    expect(hrefs({ "audit.read": "own" })).not.toContain("/settings/system");
    expect(hrefs({ "audit.read": "all" })).toContain("/settings/system");
  });
});

describe("an administrator's menu", () => {
  const all = { "salary.read": "all", "bidding.read": "all", "reports.my_performance": "all", "reports.financial": "all" };
  const shown = (isAdmin: boolean) =>
    NAV.flatMap((s) => s.items)
      .filter((i) => canSee(i, all, false, isAdmin))
      .map((i) => i.label);

  it("leaves out their own pages", () => {
    for (const label of ["My Salary", "My Bidding", "My Performance"]) expect(shown(true)).not.toContain(label);
    expect(shown(true)).toContain("Overview"); // company reports stay
  });

  it("keeps them for everyone else with the same permissions", () => {
    for (const label of ["My Salary", "My Bidding", "My Performance"]) expect(shown(false)).toContain(label);
  });
});

describe("an employee's reports", () => {
  const employee = { "reports.my_performance": "own" };
  const hrefs = (isHire: boolean) =>
    NAV.flatMap((s) => s.items)
      .filter((i) => canSee(i, employee, isHire))
      .map((i) => i.href);

  it("include Customer & Supplier Analysis and Income & Expenses, with their own share", () => {
    expect(hrefs(false)).toEqual(expect.arrayContaining(["/reports/parties", "/reports/trends"]));
    expect(hrefs(false)).not.toContain("/reports/cash-flow"); // company-only reports stay closed
  });

  it("leave out Employee Performance when they see only their own salary; My Performance covers it", () => {
    const own = { ...employee, "salary.read": "own" };
    expect(NAV.flatMap((s) => s.items).filter((i) => canSee(i, own, false)).map((i) => i.href)).not.toContain("/reports/employee-performance");
    const everyone = { "salary.read": "all" };
    expect(NAV.flatMap((s) => s.items).filter((i) => canSee(i, everyone, false)).map((i) => i.href)).toContain("/reports/employee-performance");
  });

  it("include Project Effectiveness for their own projects; finance sees every project", () => {
    const hrefs = (permissions: Record<string, string>, isHire = false) =>
      NAV.flatMap((s) => s.items).filter((i) => canSee(i, permissions, isHire)).map((i) => i.href);
    expect(hrefs(employee)).toContain("/reports/project-effectiveness");
    expect(hrefs({ "projects.read_financials": "all" })).toContain("/reports/project-effectiveness");
    expect(hrefs({ "projects.read": "project" })).not.toContain("/reports/project-effectiveness");
    expect(hrefs(employee, true)).not.toContain("/reports/project-effectiveness");
  });

  it("not for hired managers", () => {
    expect(hrefs(true)).not.toContain("/reports/parties");
    expect(hrefs(true)).not.toContain("/reports/trends");
  });
});
