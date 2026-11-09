import { expect, test, type Page } from "@playwright/test";

import { boardCell, boardRow, pick, signIn, submitPayment } from "./helpers";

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
