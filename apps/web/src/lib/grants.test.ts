import { describe, expect, it } from "vitest";

import { hasGrant } from "@/lib/grants";

describe("hasGrant", () => {
  const employee = { "payments.create": "own", "projects.read": "project" };
  const finance = { "payments.create": "all" };

  it("any scope counts unless one is asked for", () => {
    expect(hasGrant(employee, "payments.create")).toBe(true);
    expect(hasGrant(employee, "payments.submit")).toBe(false);
  });

  it("own records are not every record", () => {
    expect(hasGrant(employee, "payments.create", "all")).toBe(false);
    expect(hasGrant(finance, "payments.create", "all")).toBe(true);
    expect(hasGrant(employee, "projects.read", "project")).toBe(true);
    expect(hasGrant(employee, "projects.read", "all")).toBe(false);
  });
});

describe("department scope", () => {
  const manager = { "salary.read": "department" };

  it("covers own and project, not everything", () => {
    expect(hasGrant(manager, "salary.read")).toBe(true);
    expect(hasGrant(manager, "salary.read", "project")).toBe(true);
    expect(hasGrant(manager, "salary.read", "department")).toBe(true);
    expect(hasGrant(manager, "salary.read", "all")).toBe(false);
  });
});
