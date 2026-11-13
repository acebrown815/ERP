import { expect, test } from "@playwright/test";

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
  await admin.close();

  // Employee A writes this week's report and submits it.
  const alice = await browser.newPage();
  await signIn(alice, "alice@example.com");
  await alice.getByRole("link", { name: "Weekly Report" }).click();
  await expect(alice).toHaveURL(/\/weekly-report$/);
  await expect(alice.getByRole("heading", { name: "Weekly report" })).toBeVisible();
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

  // Employee B, the manager, is notified and reviews it.
  const bob = await browser.newPage();
  await signIn(bob, "bob@example.com");
  await expect(bob.getByRole("button", { name: /Notifications, \d+ unread/ })).toBeVisible();
  await bob.goto("/weekly-report");
  await bob.getByRole("link", { name: "Team reports" }).click();
  const row = bob.getByRole("row").filter({ hasText: "Employee A" });
  await expect(row).toContainText(/On time|Late/);
  await expect(row).toContainText("ABC Web Platform");
  await bob.screenshot({ path: "test-results/weekly-team.png", fullPage: true });
  await row.getByRole("link", { name: "Employee A" }).click();
  await expect(bob.getByRole("heading", { name: "Employee A's weekly report" })).toBeVisible();
  await expect(bob.getByText("Shipped the checkout page")).toBeVisible();
  await expect(bob.locator(".rich-text strong")).toHaveText("login timeout"); // the formatting is kept
  await expect(bob.locator("li em")).toHaveText("integration"); // in the plan too, one item per bullet
  await expect(bob.getByText("Load testing")).toBeVisible();
  await expect(bob.getByText("At risk")).toBeVisible();
  await bob.screenshot({ path: "test-results/weekly-detail.png", fullPage: true });
  await bob.getByRole("radio", { name: /^5/ }).click();
  await bob.getByRole("button", { name: "Save rating" }).click();
  await expect(bob.getByText("Reviewed by Bob Developer: 5/5")).toBeVisible();
  await bob.getByLabel("Write a comment").fill("Great week. Flag the payment provider early if it slips.");
  await bob.getByRole("button", { name: "Send" }).click();
  await expect(bob.getByText("Great week. Flag the payment provider early")).toBeVisible();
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
});
