import { expect, test } from "@playwright/test";

import { signIn } from "./helpers";

test("visitors see the company page without signing in; the ERP still needs sign-in", async ({ page, request }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Software, AI and data products");
  await expect(page.getByRole("heading", { name: "From idea to running product" })).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); // load the lazy images
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: "test-results/site-desktop.png", fullPage: true });

  // The ERP is not public.
  for (const path of ["/dashboard", "/reports/overview", "/projects"]) {
    await page.goto(path);
    await expect(page).toHaveURL(/\/login\?next=/);
  }

  // The illustrations and the link-preview image load for visitors, without signing in.
  for (const img of ["/images/hero-art.webp", "/images/service-ai.webp", "/images/share.jpg"]) {
    const res = await request.get(img, { maxRedirects: 0 });
    expect(res.status(), img).toBe(200);
  }
  await page.goto("/");
  await expect(page.locator('meta[property="og:image"]')).toHaveAttribute("content", /\/images\/share\.jpg$/);

  // Search engines may index the company page only.
  const robots = await (await request.get("/robots.txt")).text();
  expect(robots).toContain("Allow: /$");
  expect(robots).toContain("Disallow: /");

  await page.goto("/");
  await page.getByRole("link", { name: "Staff sign in" }).first().click();
  await expect(page).toHaveURL(/\/login$/);
});

test("on a phone the page reads in one column", async ({ browser }) => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBe(0); // no sideways scrolling
  await page.screenshot({ path: "test-results/site-phone.png", fullPage: true });
  await page.close();
});

test("staff who are signed in can go straight back to the ERP", async ({ page }) => {
  await signIn(page, "finance@example.com");
  await page.goto("/");
  await page.getByRole("link", { name: "Open dashboard" }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
});
