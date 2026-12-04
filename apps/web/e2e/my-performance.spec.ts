import { expect, test } from "@playwright/test";

import { signIn } from "./helpers";

test("an employee sees their own performance, and Settings → Roles decides who may", async ({ browser }) => {
  const alice = await browser.newPage();
  await signIn(alice, "alice@example.com");
  await alice.getByRole("button", { name: "Performance", exact: true }).click();
  await alice.getByRole("link", { name: "My Performance" }).click();
  await expect(alice.getByRole("heading", { name: "My performance" })).toBeVisible();
  await expect(alice.getByText("Your revenue, last 90 days")).toBeVisible();
  await expect(alice.getByRole("heading", { name: "Your projects and customers" })).toBeVisible();
  await expect(alice.getByRole("heading", { name: "To keep an eye on" })).toBeVisible();
  await alice.screenshot({ path: "test-results/my-performance.png", fullPage: true });

  // The Watchlist shows them what concerns them: no colleagues, no company-wide findings, nothing to act on.
  await alice.getByRole("link", { name: "Watchlist" }).click();
  await expect(alice.getByRole("heading", { name: "Watchlist" })).toBeVisible();
  await expect(alice.getByRole("button", { name: /^About you/ })).toBeVisible();
  await expect(alice.getByRole("button", { name: /^Incidents/ })).toBeVisible();
  await expect(alice.getByRole("button", { name: "Mark seen" })).toHaveCount(0);
  await expect(alice.getByText("Employee B")).toHaveCount(0);
  await alice.getByRole("tab", { name: /My customers/ }).click();
  await expect(alice.getByRole("cell", { name: "Customer ABC" })).toBeVisible();
  await alice.getByRole("tab", { name: /My projects/ }).click();
  await expect(alice.getByRole("link", { name: "ABC Web Platform" })).toBeVisible();
  await alice.screenshot({ path: "test-results/my-watchlist.png", fullPage: true });

  // The administrator takes it away from the Employee role.
  const admin = await browser.newPage();
  await signIn(admin, "admin@example.com");
  await admin.goto("/settings/roles");
  await admin.getByRole("button", { name: /^Employee \d+ users?$/ }).click();
  const scope = admin.getByLabel("Scope for View their own performance report");
  await expect(scope).toHaveValue("own");
  await scope.selectOption("");
  await admin.getByRole("button", { name: "Save permissions" }).click();
  await expect(admin.getByText("Permissions for Employee saved")).toBeVisible();

  await alice.goto("/dashboard");
  await alice.reload();
  // With nothing left in it for them, the Performance group isn't shown at all.
  await alice.getByRole("button", { name: "Performance", exact: true }).click({ timeout: 2_000 }).catch(() => {});
  await expect(alice.getByRole("link", { name: "My Performance" })).toHaveCount(0);
  await expect(alice.getByRole("link", { name: "Watchlist" })).toHaveCount(0);
  expect((await alice.request.get("/api/v1/reports/me/performance")).status()).toBe(403);

  // ...and gives it back.
  await scope.selectOption("own");
  await admin.getByRole("button", { name: "Save permissions" }).click();
  await expect(admin.getByText("Permissions for Employee saved")).toBeVisible();
  await admin.close();
  await alice.close();
});
