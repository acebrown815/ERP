import { expect, type Page, test } from "@playwright/test";

import { signIn } from "./helpers";

test("an employee submits a weekly report; their manager is told, rates it and comments", async ({ browser }) => {
  // The administrator sets Employee A to report to Employee B.
  const admin = await browser.newPage();
  await signIn(admin, "admin@example.com");
  await admin.goto("/employees");
  await admin.getByRole("row").filter({ hasText: "Employee A" }).getByRole("button", { name: "Edit" }).click();
  await admin.getByLabel("Reports to").selectOption({ label: "Employee B" });
  await admin.getByRole("dialog").getByRole("button", { name: "Save" }).click();
  await expect(admin.getByRole("dialog")).toHaveCount(0);
  // Weekly reports are written by roles that have it (Project Manager by default): the Employee role gets it here.
  const duty = await setEmployeesWriteReports(admin, "own");
  await admin.close();

  // Employee A writes this week's report and submits it.
  const alice = await browser.newPage();
  await signIn(alice, "alice@example.com");
  await alice.getByRole("button", { name: "Performance", exact: true }).click();
  await alice.getByRole("link", { name: "Weekly Report" }).click();
  await expect(alice).toHaveURL(/\/weekly-report$/);
  // The overview first: this week's state and the one thing to do.
  await expect(alice.getByRole("heading", { name: "Weekly report", exact: true })).toBeVisible();
  // After Friday 18:00 (a run on Friday evening or the weekend) this week is already overdue.
  await expect(alice.getByText(/^(Not started|Overdue)$/).first()).toBeVisible();
  await alice.getByRole("link", { name: "Write this week's report" }).click();
  await expect(alice).toHaveURL(/\/weekly-report\?week=\d{4}-\d{2}-\d{2}$/);
  await alice.getByLabel("Add a project").selectOption({ label: "ABC Web Platform" });
  await alice.getByLabel("Time %").fill("70");
  await alice.getByLabel("Status").selectOption({ label: "At risk" });
  // A rich-text editor: type, then make the last words bold with the toolbar.
  const done = alice.getByRole("textbox", { name: "What I did this week" });
  await done.click();
  await done.pressSequentially("Shipped the checkout page and fixed the ");
  await alice.getByRole("toolbar").first().getByRole("button", { name: "Bold (Ctrl+B)" }).click();
  await done.pressSequentially("login timeout");
  await expect(done.locator("strong")).toHaveText("login timeout");
  // The plan: the same editor, one item per line (Enter starts the next one).
  const plan = alice.getByRole("textbox", { name: "Plan for next week" });
  await plan.click();
  await plan.pressSequentially("Payment provider ");
  await alice.getByRole("toolbar").nth(1).getByRole("button", { name: "Italic (Ctrl+I)" }).click();
  await plan.pressSequentially("integration");
  await plan.press("Enter");
  await alice.getByRole("toolbar").nth(1).getByRole("button", { name: "Italic (Ctrl+I)" }).click();
  await plan.pressSequentially("Load testing");
  await expect(plan.locator("p")).toHaveCount(2);
  await alice.getByRole("radio", { name: /^4/ }).click();
  await alice.screenshot({ path: "test-results/weekly-form.png", fullPage: true });
  await alice.getByRole("button", { name: "Submit report" }).click();
  await expect(alice.getByText("Report submitted. Your manager has been notified.")).toBeVisible();
  await expect(alice.getByRole("button", { name: "Save changes" })).toBeVisible();
  // After saving, the plan reopens exactly as typed: the same lines, not turned into a list.
  await expect(plan.locator("p")).toHaveCount(2);
  await expect(plan.locator("ul")).toHaveCount(0);
  await expect(plan.locator("em")).toHaveText("integration");

  // A draft left for last week, so the overview has an earlier week to list.
  const csrf = (await alice.context().cookies()).find((c) => c.name === "erp_csrf")?.value ?? "";
  const mine = (await (await alice.request.get("/api/v1/work-reports/mine")).json()) as { this_week: string };
  const monday = new Date(`${mine.this_week}T00:00:00Z`);
  monday.setUTCDate(monday.getUTCDate() - 7);
  const lastWeek = monday.toISOString().slice(0, 10);
  const draft = await alice.request.put(`/api/v1/work-reports/mine/${lastWeek}`, {
    headers: { "X-CSRF-Token": decodeURIComponent(csrf) },
    data: { done: "<p>Set up the project.</p>", plans: [], projects: [] },
  });
  expect(draft.ok()).toBe(true);

  // Back on the overview, this week shows as submitted, with its numbers; last week is listed below.
  await alice.getByRole("link", { name: "All weeks" }).click();
  await expect(alice).toHaveURL(/\/weekly-report$/);
  await expect(alice.getByText(/^Submitted( late)?$/).first()).toBeVisible();
  await expect(alice.getByRole("link", { name: "Edit report" })).toBeVisible();
  await expect(alice.getByText("Recent weeks")).toBeVisible();
  await expect(alice.getByRole("link", { name: /Continue draft/ })).toBeVisible();
  await alice.waitForTimeout(800);
  await alice.screenshot({ path: "test-results/weekly-overview.png", fullPage: true });
  // Any earlier week can be written from the overview.
  await alice.getByLabel("Write another week").selectOption({ index: 2 });
  await expect(alice).toHaveURL(/\?week=\d{4}-\d{2}-\d{2}$/);
  await expect(alice.getByRole("heading", { name: /^Weekly report · / })).toBeVisible();
  await alice.getByRole("link", { name: "All weeks" }).click();
  await alice.getByRole("link", { name: "Edit report" }).click();
  await expect(alice).toHaveURL(/\?week=/);

  // Employee B, the manager, is notified and reviews it.
  const bob = await browser.newPage();
  await signIn(bob, "bob@example.com");
  await expect(bob.getByRole("button", { name: /Notifications, \d+ unread/ })).toBeVisible();
  await bob.goto("/weekly-report");
  // A manager has their own report and their team's, as two tabs.
  await expect(bob.getByText("Your team this week")).toBeVisible();
  await bob.getByRole("navigation", { name: "Weekly report views" }).getByRole("link", { name: "My team" }).click();
  await expect(bob).toHaveURL(/\/weekly-report\/team$/);
  await expect(bob.getByText("Needs your attention")).toBeVisible();
  await expect(bob.locator("li").filter({ hasText: "Waiting for your rating" })).toContainText("Employee A");
  const row = bob.locator("li").filter({ hasText: "ABC Web Platform" }); // "Everyone this week": projects are listed
  await expect(row).toContainText("Employee A");
  await expect(row).toContainText(/On time|Late/);
  await bob.screenshot({ path: "test-results/weekly-team.png", fullPage: true });
  await row.getByRole("link", { name: "Employee A" }).click();
  await expect(bob.getByRole("heading", { name: "Employee A's weekly report" })).toBeVisible();
  await expect(bob.getByText("Shipped the checkout page")).toBeVisible();
  await expect(bob.locator(".rich-text strong")).toHaveText("login timeout"); // the formatting is kept
  await expect(bob.locator(".rich-text em")).toHaveText("integration"); // the plan too, shown as it was typed
  await expect(bob.getByText("Load testing")).toBeVisible();
  await expect(bob.getByText("At risk")).toBeVisible();
  await bob.screenshot({ path: "test-results/weekly-detail.png", fullPage: true });
  await bob.getByRole("radio", { name: /^5/ }).click();
  await bob.getByRole("button", { name: "Save rating" }).click();
  await expect(bob.getByText("Reviewed by Bob Developer: 5/5")).toBeVisible();
  await bob.getByLabel("Write a comment").fill("Great week. Flag the payment provider early if it slips.");
  await bob.getByRole("button", { name: "Send" }).click();
  await expect(bob.getByText("Great week. Flag the payment provider early")).toBeVisible();
  // The old address of the team view still works: it opens the team page.
  await bob.goto("/weekly-report?view=team");
  await expect(bob).toHaveURL(/\/weekly-report\/team$/);
  await expect(bob.getByText("Nothing waiting. Everyone's reports are in hand.")).toBeVisible();
  await bob.close();

  // Employee A sees the review and the comment; the report is now locked.
  await alice.reload();
  await expect(alice.getByText("This report has been reviewed")).toBeVisible();
  await expect(alice.getByRole("button", { name: "Save changes" })).toHaveCount(0);
  await alice.getByRole("link", { name: "Comments" }).click();
  await expect(alice.getByText("Great week. Flag the payment provider early")).toBeVisible();
  await alice.getByLabel("Write a comment").fill("Thanks, will do.");
  await alice.getByRole("button", { name: "Send" }).click();
  await expect(alice.getByText("Thanks, will do.")).toBeVisible();

  // Their progress page shows the week.
  await alice.getByRole("link", { name: "Progress" }).click();
  await expect(alice.getByRole("heading", { name: "Employee A: progress" })).toBeVisible();
  await expect(alice.getByText("ABC Web Platform").first()).toBeVisible();
  await alice.screenshot({ path: "test-results/weekly-progress.png", fullPage: true });
  await alice.close();

  // An administrator (no reports of their own) gets the team's overview on the same page.
  const boss = await browser.newPage();
  await signIn(boss, "admin@example.com");
  await boss.goto("/weekly-report");
  await expect(boss.getByRole("heading", { name: "Weekly reports" })).toBeVisible();
  await expect(boss.getByText("Needs your attention")).toBeVisible();
  const everyone = boss.locator("li").filter({ hasText: "Employee A" }).first();
  await expect(everyone).toBeVisible();
  await boss.waitForTimeout(800);
  await boss.screenshot({ path: "test-results/weekly-admin.png", fullPage: true });
  // ...and takes it away from the Employee role again, as it was.
  await setEmployeesWriteReports(boss, duty);
  await boss.close();
});

/** Settings → Roles → Employee: "Write a weekly report every week" set to `scope` ("" = No access). Returns what it
 * was before. */
async function setEmployeesWriteReports(admin: Page, scope: string): Promise<string> {
  await admin.goto("/settings/roles");
  await admin.getByRole("button", { name: /^Employee \d+ users?$/ }).click();
  const select = admin.getByLabel("Scope for Write a weekly report every week");
  const before = await select.inputValue();
  if (before !== scope) {
    await select.selectOption(scope);
    await admin.getByRole("button", { name: "Save permissions" }).click();
    await expect(admin.getByText("Permissions for Employee saved")).toBeVisible();
  }
  return before;
}
