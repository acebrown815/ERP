import { expect, test } from "@playwright/test";

import { signIn } from "./helpers";

// Runs first (files run in name order), on the demo data: this month has a 10,000 receipt and a 420.50 expense.
test("finance sees the overview: headline numbers and findings that link to the detail", async ({ page }) => {
  await signIn(page, "finance@example.com");
  await page.getByRole("button", { name: "Finance Reports", exact: true }).click(); // the sidebar group
  await page.getByRole("link", { name: "Overview" }).click();
  await expect(page).toHaveURL(/\/reports\/overview$/);
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  for (const tile of ["Cash now", "Active customers", "Active employees", "Active projects"]) {
    await expect(page.getByText(tile, { exact: true })).toBeVisible();
  }
  await expect(page.getByText("10,000.00").first()).toBeVisible();
  await expect(page.getByText(/so far: 10,000\.00 USD in, 420\.50 USD out\./)).toBeVisible();
  await expect(page.getByText("Still reading the other reports…")).toHaveCount(0, { timeout: 15_000 });
  await page.waitForTimeout(1500); // charts animate in
  await page.screenshot({ path: "test-results/overview.png", fullPage: true });

  await page.getByRole("link", { name: "Monthly summary →" }).first().click();
  await expect(page).toHaveURL(/\/reports\/monthly$/);
  await expect(page.getByText("Months are salary periods")).toBeVisible();
});

test("employees don't get the company overview", async ({ page }) => {
  await signIn(page, "bob@example.com");
  await page.getByRole("button", { name: "Finance Reports", exact: true }).click();
  await expect(page.getByRole("link", { name: "Monthly Summary" })).toBeVisible(); // their own months
  await expect(page.getByRole("link", { name: "Overview" })).toHaveCount(0);
});
