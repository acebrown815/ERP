import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import { boardCell, boardRow, PASSWORD, pick, signIn, submitPayment } from "./helpers";

// The second test uses the permissions the first one grants.
test.describe.configure({ mode: "serial" });

async function grantOwn(page: Page, label: string) {
  await page.getByLabel(`Scope for ${label}`).selectOption("own");
}

// Runs after payroll.spec.ts (files run in name order): Employee A has 9,000.00 of revenue and B 6,000.00 by then.
test("with Own records in Settings → Roles, an employee records, cancels and amends their own payment", async ({
  browser,
}) => {
  // The administrator gives the Employee role the payment permissions for their own records.
  const admin = await browser.newPage();
  await signIn(admin, "admin@example.com");
  await admin.goto("/settings/roles");
  await admin.getByRole("button", { name: /^Employee \d+ users?$/ }).click();
  await grantOwn(admin, "Create payment entries");
  await grantOwn(admin, "Submit payment entries");
  await grantOwn(admin, "Cancel and amend payment entries");
  // Employees see no projects by default; running their own (with a hire) is opted into here too.
  await grantOwn(admin, "Create and run own projects, and select a hire");
  await admin.getByRole("button", { name: "Save permissions" }).click();
  await expect(admin.getByText("Permissions for Employee saved")).toBeVisible();
  await admin.close();

  // Employee A records money a customer paid on their project. The project usually splits 60/40 with Employee B.
  const page = await browser.newPage();
  await signIn(page, "alice@example.com");
  await page.goto("/accounting/payment-entries");
  await page.getByRole("link", { name: "New payment" }).click();
  await expect(page.getByRole("radio", { name: /Transfer/ })).toHaveCount(0);
  await page.getByLabel("Purpose").selectOption({ label: "Project / Customer Payment" });
  await pick(page, "party", "Customer ABC");
  await pick(page, "paid_to", "Company Checking");
  await page.getByLabel("Method").selectOption({ label: "Bank Transfer" });
  await page.locator("#amount").fill("800");
  await pick(page, "project", "ABC Web Platform");
  await expect(page.getByRole("note")).toContainText("Counted as your revenue in full");
  await submitPayment(page);
  await expect(page.getByRole("button", { name: "Mark as checked against bank" })).toHaveCount(0); // finance only

  // The amount was wrong: cancel it and enter the corrected copy.
  await page.getByRole("button", { name: "Cancel payment" }).click();
  await page.getByLabel("Reason").fill("Wrong amount, it was 1,000");
  await page.getByRole("dialog").getByRole("button", { name: "Cancel payment" }).click();
  await expect(page.getByText("Cancelled", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: /Amend/ }).click();
  await expect(page.locator("#amount")).toHaveValue("800");
  await page.locator("#amount").fill("1000");
  await submitPayment(page);
  await expect(page.locator("tr", { hasText: "Employee A" })).toContainText("1,000.00");
  await page.close();

  // Finance sees only the corrected one, all of it credited to A and none to B.
  const finance = await browser.newPage();
  await signIn(finance, "finance@example.com");
  await finance.goto("/employees/salary");
  await expect(await boardCell(finance, boardRow(finance, "Employee A"), "Revenue")).toHaveText("10,000.00");
  await expect(await boardCell(finance, boardRow(finance, "Employee B"), "Revenue")).toHaveText("6,000.00");
  await finance.close();
});

async function signedIn(playwright: { request: { newContext: (o: { baseURL?: string }) => Promise<APIRequestContext> } }, baseURL: string | undefined, email: string) {
  const ctx = await playwright.request.newContext({ baseURL });
  const res = await ctx.post("/api/v1/auth/login", { data: { email, password: PASSWORD } });
  expect(res.ok()).toBe(true);
  const csrf = ((await res.json()) as { csrf_token: string }).csrf_token;
  return { ctx, headers: { "X-CSRF-Token": csrf } };
}

test("an employee pays the hire on a project they manage", async ({ browser, playwright, baseURL }) => {
  // Set up through the API: a hired manager, and a project Employee A runs with that hire.
  const admin = await signedIn(playwright, baseURL, "admin@example.com");
  const roles = (await (await admin.ctx.get("/api/v1/roles")).json()) as { id: string; key: string }[];
  const hireRole = roles.find((r) => r.key === "hired_manager")!;
  const user = await admin.ctx.post("/api/v1/users", {
    headers: admin.headers,
    data: { email: "jordan@example.com", full_name: "Jordan Hire", password: PASSWORD, role_ids: [hireRole.id] },
  });
  expect(user.ok(), await user.text()).toBe(true);
  const types = (await (await admin.ctx.get("/api/v1/categories?group=employment_type")).json()) as { id: string; system_key: string }[];
  const hire = await admin.ctx.post("/api/v1/employees", {
    headers: admin.headers,
    data: {
      full_name: "Jordan Hire",
      employment_type_category_id: types.find((t) => t.system_key === "contractor")!.id,
      start_date: "2026-01-01",
      is_hired_manager: true,
      user_id: ((await user.json()) as { id: string }).id,
    },
  });
  expect(hire.ok(), await hire.text()).toBe(true);
  const hireId = ((await hire.json()) as { id: string }).id;
  const projectTypes = (await (await admin.ctx.get("/api/v1/categories?group=project_type")).json()) as { id: string }[];
  await admin.ctx.dispose();

  const alice = await signedIn(playwright, baseURL, "alice@example.com");
  const project = await alice.ctx.post("/api/v1/projects", {
    headers: alice.headers,
    data: { name: "Alice's Build", project_type_category_id: projectTypes[0]!.id, hire_employee_id: hireId },
  });
  expect(project.ok(), await project.text()).toBe(true);
  await alice.ctx.dispose();

  // On the screens: Pay, Hired Manager Payment, the project; the hire and the charge fill in.
  const page = await browser.newPage();
  await signIn(page, "alice@example.com");
  await page.goto("/accounting/payment-entries/new");
  await page.getByRole("radio", { name: /^Pay/ }).click();
  await page.getByLabel("Purpose").selectOption({ label: "Hired Manager Payment" });
  await pick(page, "project", "Alice's Build");
  await expect(page.locator("#party")).toHaveValue("Jordan Hire");
  await expect(page.locator("#charged_to")).toHaveValue("Employee A");
  await pick(page, "paid_from", "Company Checking");
  await page.getByLabel("Method").selectOption({ label: "Bank Transfer" });
  await page.locator("#amount").fill("250");
  await expect(page.getByRole("note")).toContainText("charged to you");
  await submitPayment(page);
  await expect(page.getByText("Jordan Hire").first()).toBeVisible();
  await page.close();
});
