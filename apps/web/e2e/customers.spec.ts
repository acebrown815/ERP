import { expect, test } from "@playwright/test";

import { pick, signIn } from "./helpers";

// Customers under whoever introduced them. Adds two customers and no payments, so the other tests' figures stay put.
test("a customer introduced by a broker shows under them", async ({ page }) => {
  await signIn(page, "finance@example.com");

  for (const name of ["Broker Anna", "Client Mich"]) {
    await page.goto("/parties/customers");
    await page.getByRole("button", { name: "New customer" }).click();
    await page.locator("#p_name").fill(name);
    if (name === "Client Mich") await pick(page, "p_intro", "Broker Anna");
    await page.getByRole("dialog").locator("button[type=submit]").click();
    await expect(page.getByText(`${name} added`)).toBeVisible();
  }

  // The tree: Mich indented under Anna, who shows how many she introduced.
  await page.goto("/parties/customers");
  const anna = page.getByRole("row").filter({ hasText: "Broker Anna" });
  await expect(anna).toContainText("introduced 1");
  const rows = await page.getByRole("row").allTextContents();
  const at = (name: string) => rows.findIndex((r) => r.includes(name));
  expect(at("Client Mich")).toBe(at("Broker Anna") + 1);

  // Collapsing Anna hides Mich.
  await page.getByRole("button", { name: "Hide customers introduced by Broker Anna" }).click();
  await expect(page.getByRole("row").filter({ hasText: "Client Mich" })).toHaveCount(0);

  // Each side's page links to the other.
  await anna.getByRole("link", { name: "Broker Anna" }).click();
  await expect(page.getByText("Introduced by Broker Anna (1)")).toBeVisible();
  await page.getByRole("link", { name: /Client Mich/ }).click();
  await expect(page.getByText("Introduced by")).toBeVisible();
  await expect(page.getByRole("link", { name: "Broker Anna" })).toBeVisible();

  // The brokers report lists Anna with the customer she brought.
  await page.getByRole("button", { name: "Finance Reports", exact: true }).click();
  await page.getByRole("link", { name: "Customer & Supplier Analysis" }).click();
  await page.getByRole("radio", { name: "Brokers" }).click();
  const broker = page.getByRole("row").filter({ hasText: "Broker Anna" });
  await expect(broker).toContainText("0 of 1"); // introduced one, who hasn't paid yet
  await page.getByRole("button", { name: "Show the customers Broker Anna introduced" }).click();
  await expect(page.getByRole("row").filter({ hasText: "Client Mich" })).toContainText("Never paid");
});
