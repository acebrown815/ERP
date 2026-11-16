import { expect, test } from "@playwright/test";

import { signIn } from "./helpers";

const CSV = [
  "Date,Platform,Account,Type,Job title,Job link,Client,Rate type,Amount,Currency,Connects,Status,Notes",
  "2026-11-03,Upwork,Main profile,Proposal,Shopify store migration,https://www.upwork.com/jobs/~e2e1,Bright Co,Fixed,600,USD,12,Replied,",
  "2026-11-04,micro1,,Application,AI trainer: Python,,micro1,Hourly,30,USD,,Interview,Assessment passed",
].join("\n");

test("people record platform bids by hand and from a CSV, and everyone sees how they go", async ({ browser }) => {
  const alice = await browser.newPage();
  await signIn(alice, "alice@example.com");
  await alice.getByRole("button", { name: "Bidding" }).click(); // the sidebar group
  await alice.getByRole("link", { name: "All Bids" }).click();
  await expect(alice).toHaveURL(/\/bidding\/bids$/);
  await expect(alice.getByRole("heading", { name: "All bids" })).toBeVisible();
  await expect(alice.getByText("No bids in this period")).toBeVisible();

  // By hand: Date, Platform, Title and Link up front; the rest under "More details".
  await alice.getByRole("button", { name: "Add bid" }).first().click();
  const form = alice.getByRole("dialog");
  await form.getByLabel("Platform").selectOption({ label: "Upwork" });
  await form.getByLabel("Title").fill("Next.js dashboard for a logistics startup");
  await form.getByLabel("Link").fill("https://www.upwork.com/jobs/~e2e0");
  await expect(form.getByLabel("Amount")).toHaveCount(0);
  await form.getByRole("button", { name: /More details/ }).click();
  await expect(form.getByLabel("Type", { exact: true })).toHaveValue("proposal"); // Upwork's default
  await form.getByLabel("Rate type").selectOption({ label: "Fixed" });
  await form.getByLabel("Amount").fill("800");
  await form.getByLabel("Credits").fill("16");
  await form.getByRole("button", { name: "Add bid" }).click();
  await expect(alice.getByText("Bid added")).toBeVisible();
  await expect(alice.getByText("1 still open")).toBeVisible();

  // From a CSV file: a preview first, then the import.
  await alice.getByRole("button", { name: "Import" }).click();
  const dialog = alice.getByRole("dialog");
  await dialog.getByLabel("CSV file").setInputFiles({ name: "bids.csv", mimeType: "text/csv", buffer: Buffer.from(CSV) });
  await dialog.getByRole("button", { name: "Preview" }).click();
  await expect(dialog.getByText("2 new")).toBeVisible();
  await alice.screenshot({ path: "test-results/platform-bids-import.png", fullPage: true });
  await dialog.getByRole("button", { name: "Import 2 bids" }).click();
  await expect(alice.getByText("2 added, 0 updated")).toBeVisible();

  // Mark one hired from the list.
  await alice.getByRole("button", { name: "All bids" }).click();
  await expect(alice.getByRole("row")).toHaveCount(4); // header + 3 bids
  await alice.getByLabel("Status of Next.js dashboard for a logistics startup").selectOption({ label: "Hired" });
  await expect(alice.getByText("Marked hired")).toBeVisible();
  await alice.screenshot({ path: "test-results/platform-bids-list.png", fullPage: true });

  await alice.getByRole("button", { name: "Overview" }).click();
  await expect(alice).toHaveURL(/\/bidding\/bids$/);
  await expect(alice.getByLabel(/^Status of /)).toHaveCount(0); // the list has gone
  await expect(alice.getByText("800.00 USD").first()).toBeVisible(); // won
  await expect(alice.getByRole("row").filter({ hasText: "Upwork" })).toContainText("2");
  await alice.waitForTimeout(800); // the chart animates in
  await alice.screenshot({ path: "test-results/platform-bids-overview.png", fullPage: true });
  await alice.close();

  // A colleague sees them all, without changing them.
  const bob = await browser.newPage();
  await signIn(bob, "bob@example.com");
  await bob.goto("/bidding/bids?tab=bids");
  await expect(bob.getByRole("row").filter({ hasText: "Shopify store migration" })).toContainText("Employee A");
  await expect(bob.getByLabel(/^Status of /)).toHaveCount(0);
  await expect(bob.getByRole("button", { name: /^Edit / })).toHaveCount(0);
  await bob.close();

  // Administrators keep the list of platforms.
  const admin = await browser.newPage();
  await signIn(admin, "admin@example.com");
  await admin.goto("/settings/bid-platforms");
  await expect(admin.getByRole("row").filter({ hasText: "micro1" })).toContainText("AI training");
  await admin.close();
});
