import { expect, test } from "@playwright/test";

import { signIn } from "./helpers";

test("visitors see the company page without signing in; the ERP still needs sign-in", async ({ page, request }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Software & AI");
  await expect(page.getByRole("heading", { name: "From idea to running product." })).toBeVisible();
  await expect(page.getByRole("link", { name: "Chonryong home" })).toBeVisible(); // our logo and name, not the template's
  await expect(page.getByText(/novaforge|example.com/i)).toHaveCount(0);
  await expect(page.locator("article.service-card")).toHaveCount(6);
  // Logos from the local preview folder never reach a real build (lib/customers-preview.ts).
  await expect(page.getByText("Local preview only")).toHaveCount(0);
  await expect(page.locator('img[src*="customers-preview"]')).toHaveCount(0);
  await expect(page.locator('img[src*="services-preview"]')).toHaveCount(0); // lib/services-preview.ts
  await expect(page.locator('video[src*="hero-preview"]')).toHaveCount(0); // lib/hero-preview.ts
  await expect(page.getByText("[Placeholder until")).toHaveCount(0); // lib/testimonials-preview.ts
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: "test-results/site-desktop.png", fullPage: true });

  // Light by default; the switch turns it dark and the choice survives a reload.
  const site = page.locator(".site");
  await expect(site).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: "Switch to dark theme" }).click();
  await expect(site).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(site).toHaveAttribute("data-theme", "dark");
  await page.screenshot({ path: "test-results/site-desktop-dark.png", fullPage: true });
  await page.getByRole("button", { name: "Switch to light theme" }).click();

  // The template's styles stay on the public page: the sign-in page keeps the ERP's own look.
  await page.goto("/login");
  expect(await page.evaluate(() => getComputedStyle(document.body).fontFamily)).not.toContain("DM Sans");

  // The ERP is not public.
  for (const path of ["/dashboard", "/reports/overview", "/projects"]) {
    await page.goto(path);
    await expect(page).toHaveURL(/\/login\?next=/);
  }

  // The illustrations and the link-preview image load for visitors, without signing in.
  for (const img of ["/icons/icon128.png", "/images/share.jpg"]) {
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
  await page.getByRole("banner").getByRole("link", { name: "Staff sign in" }).click();
  await expect(page).toHaveURL(/\/login$/);
});

test("on a phone the page reads in one column", async ({ browser }) => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBe(0); // no sideways scrolling
  // The menu opens and closes, and its links jump to the sections.
  await page.getByRole("button", { name: "Toggle navigation" }).click();
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "FAQ" }).click();
  await expect(page.getByRole("button", { name: "Toggle navigation" })).toHaveAttribute("aria-expanded", "false");
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: "test-results/site-phone.png", fullPage: true });
  await page.close();
});

test("staff who are signed in can go straight back to the ERP", async ({ page }) => {
  await signIn(page, "finance@example.com");
  await page.goto("/");
  await page.getByRole("banner").getByRole("link", { name: "Open dashboard" }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
});

test("the contact form prepares an email to the company", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Prepare email" }).click();
  await expect(page.getByRole("status")).toHaveText("Please complete the required fields.");
  await page.getByLabel("Your name").fill("Jane Smith");
  await page.getByLabel("Work email").fill("jane@company.com");
  await page.getByLabel("What can we help with?").selectOption("Data engineering");
  await page.getByLabel("Project details").fill("We need a data pipeline for our sales data.");
  await page.getByRole("button", { name: "Prepare email" }).click();
  await expect(page.getByRole("status")).toContainText("Your email app will open");
});
