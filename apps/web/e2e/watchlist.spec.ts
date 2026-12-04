import { expect, test } from "@playwright/test";

import { PASSWORD, signIn } from "./helpers";

const daysAgo = (n: number) => new Date(Date.now() - n * 86_400_000).toISOString().slice(0, 10);

// Runs last (files run in name order), so the history it adds can't change the other tests' figures.
test("the watchlist names a regular customer who went quiet", async ({ page, playwright, baseURL }) => {
  // Through the API: a customer who paid every 30 days, until 75 days ago: overdue by their own rhythm, still watched.
  const ctx = await playwright.request.newContext({ baseURL });
  const login = await ctx.post("/api/v1/auth/login", { data: { email: "finance@example.com", password: PASSWORD } });
  const headers = { "X-CSRF-Token": ((await login.json()) as { csrf_token: string }).csrf_token };
  const cat = async (group: string, key: string) =>
    ((await (await ctx.get(`/api/v1/categories?group=${group}`)).json()) as { id: string; system_key: string }[]).find((c) => c.system_key === key)!.id;
  const accounts = (await (await ctx.get("/api/v1/payment-accounts")).json()) as { id: string; name: string }[];
  const projects = (await (await ctx.get("/api/v1/projects?page_size=50")).json()) as { items: { id: string; name: string }[] };
  const party = await ctx.post("/api/v1/parties", { headers, data: { kind: "customer", name: "Quiet Client" } });
  expect(party.ok(), await party.text()).toBe(true);
  const base = {
    direction: "receive",
    party_id: ((await party.json()) as { id: string }).id,
    project_id: projects.items.find((p) => p.name === "ABC Web Platform")!.id,
    method_category_id: await cat("payment_method", "bank_transfer"),
    purpose_category_id: await cat("payment_purpose", "project_payment"),
    paid_to_payment_account_id: accounts.find((a) => a.name === "Company Checking")!.id,
    amount: "700.00",
  };
  for (const ago of [135, 105, 75]) {
    const draft = await ctx.post("/api/v1/payment-entries", { headers, data: { ...base, posting_date: daysAgo(ago) } });
    expect(draft.ok(), await draft.text()).toBe(true);
    const id = ((await draft.json()) as { id: string }).id;
    const done = await ctx.post(`/api/v1/payment-entries/${id}/submit`, { headers: { ...headers, "Idempotency-Key": crypto.randomUUID() } });
    expect(done.ok(), await done.text()).toBe(true);
  }
  await ctx.dispose();

  await signIn(page, "finance@example.com");
  await page.getByRole("button", { name: "Performance", exact: true }).click();
  await page.getByRole("link", { name: "Watchlist" }).click();
  await expect(page).toHaveURL(/\/reports\/watchlist$/);
  const card = page.getByRole("listitem").filter({ hasText: "Quiet Client" });
  await expect(card).toContainText("No payment for 75 days");
  await expect(card).toContainText("usually pays about every 30 days");
  await page.waitForTimeout(800); // let the tiles settle for the screenshot
  await page.screenshot({ path: "test-results/watchlist.png", fullPage: true });

  // Filtering by kind leaves only customers (the seen one is under Seen).
  await page.getByRole("button", { name: /^Customers/ }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "Quiet Client" })).toBeVisible();
  // Set it aside with a note: it leaves "Needs attention" and keeps the note.
  await card.getByRole("button", { name: "Mark seen" }).click();
  await page.getByLabel("Note").fill("Called them: paying next week");
  await page.getByRole("dialog").getByRole("button", { name: "Mark seen" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "Quiet Client" })).toHaveCount(0);
  await page.getByRole("radio", { name: /^Seen/ }).click();
  await expect(card).toContainText("Called them: paying next week");
  await page.getByRole("tab", { name: "History" }).click();
  await expect(page.getByRole("row").filter({ hasText: "Quiet Client" })).toContainText("Seen");
  await page.getByRole("tab", { name: /^Findings/ }).click();

  // Every customer's pattern, in its own tab.
  await page.getByRole("tab", { name: /^Customers/ }).click();
  const row = page.getByRole("row").filter({ hasText: "Quiet Client" });
  await expect(row).toContainText("Late");
  await expect(row).toContainText("days late");
  await page.screenshot({ path: "test-results/watchlist-customers.png", fullPage: true });
  await page.getByRole("tab", { name: /^Findings/ }).click();
  await card.getByRole("link", { name: "Open →" }).click();
  await expect(page).toHaveURL(/\/parties\//);
});
