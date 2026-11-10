import { expect, test } from "@playwright/test";

import { signIn } from "./helpers";

// Read-only, on the demo data: Employee A is credited with 60% of the ABC Web Platform receipt.
test("finance opens an employee's analysis from their profile", async ({ page }) => {
  await signIn(page, "finance@example.com");
  await page.goto("/employees");
  await page.getByRole("link", { name: "Employee A" }).first().click();
  await page.getByRole("link", { name: "Analysis" }).click();
  await expect(page.getByRole("heading", { name: "Employee A: analysis" })).toBeVisible();
  const dependsOn = page.getByRole("row").filter({ hasText: "ABC Web Platform" });
  await expect(dependsOn).toContainText("Customer ABC");
  await expect(dependsOn).toContainText("100.0%");
  await expect(page.getByText("Never flagged.")).toBeVisible();
});
