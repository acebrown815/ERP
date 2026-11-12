import { expect, test } from "@playwright/test";

import { signIn } from "./helpers";

test("visitors see the company page without signing in; the ERP still needs sign-in", async ({ page, request }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/$/);
  // The video hero, logo rows and services carousel from the preview folders are live on production
  // (lib/hero-preview.ts, lib/customers-preview.ts, lib/services-preview.ts).
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Your Partner in Building");
  await expect(page.locator('video[src*="hero-preview"]')).toHaveCount(1);
  await expect(page.getByRole("heading", { name: "Our Services" })).toBeVisible();
  await expect(page.locator("article.svc-card")).toHaveCount(10);
  await expect(page.locator('img[src*="customers-preview"]').first()).toBeAttached();
  // Our logo and the display name from Settings → Company (lib/company-name.ts), not the template's.
  await expect(page.locator(".site-header .brand")).toHaveAttribute("aria-label", / home$/);
  await expect(page.getByText(/novaforge|example.com/i)).toHaveCount(0);
  await expect(page.getByText("Local preview only")).toHaveCount(0);
  await expect(page.getByText("[Placeholder until")).toHaveCount(0); // lib/testimonials-preview.ts
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: "test-results/site-desktop.png", fullPage: true });

  // Light only: there is no dark-theme switch on the public site.
  await expect(page.locator(".site")).toHaveAttribute("data-theme", "light");
  await expect(page.getByRole("button", { name: /dark theme/i })).toHaveCount(0);

  // The home page shows the first five questions and links to all of them on /faq, which is public too.
  await expect(page.locator("#faq details")).toHaveCount(5);
  await page.getByRole("link", { name: /See all \d+ questions/ }).click();
  await expect(page).toHaveURL(/\/faq$/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Straight answers");
  expect(await page.locator(".faq-list details").count()).toBeGreaterThan(5);
  // Opened by a link (no reload), the fade-in content still appears: lib site-effects tracks new page content.
  // (toBeVisible ignores opacity, so check the class that shows it.)
  await expect(page.locator(".faq-list details").first()).toHaveClass(/\bvisible\b/);

  // The legal pages are public and linked from the footer.
  for (const [link, heading] of [["PRIVACY", "Privacy policy"], ["TERMS", "Terms of use"]] as const) {
    await page.locator("footer").getByRole("link", { name: link, exact: true }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(heading);
    await expect(page.locator(".legal-section").first()).toBeVisible();
  }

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
