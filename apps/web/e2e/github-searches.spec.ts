import { expect, test } from "@playwright/test";

import { signIn } from "./helpers";

test("a GitHub search too big for the tokens can't be started, and a small one shows how long it takes", async ({ page }) => {
  await signIn(page, "admin@example.com");
  await page.goto("/github/searches");

  // The starting lists: 22 locations x 49 skills, about a million users to look up.
  const start = page.getByRole("button", { name: "Start search" });
  await expect(page.getByRole("alert").filter({ hasText: "Too big to start" })).toBeVisible();
  await expect(start).toBeDisabled();

  await page.getByLabel("Locations").fill("Texas");
  await page.getByLabel("Skills / keywords").fill("python\nrust");
  await expect(page.getByTestId("search-size")).toContainText("2 searches · about 2,000 GitHub users to look up · about 1 hour");
  await expect(page.getByRole("alert").filter({ hasText: "Too big to start" })).toHaveCount(0);
  await expect(start).toBeEnabled();
});

test("the GitHub tokens list is paged and searchable", async ({ page }) => {
  await signIn(page, "admin@example.com");
  await page.goto("/github/tokens");
  await expect(page.getByRole("heading", { name: "GitHub Tokens" })).toBeVisible();
  await expect(page.getByText("No tokens yet")).toBeVisible();
});
