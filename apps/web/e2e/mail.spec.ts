import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, signIn } from "./helpers";

// The API runs with ERP_MAIL_BACKEND=fake (playwright.config.ts): an in-memory mail server where any address can
// sign in, and mail sent to an address that has signed in lands in its inbox.

async function connect(page: Page, email: string) {
  await page.getByRole("link", { name: "Mail", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Connect your mailbox" })).toBeVisible();
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Mailbox password").fill("mailbox-password-1");
  await page.getByRole("button", { name: "Connect mailbox" }).click();
  await expect(page.getByText("Mailbox connected")).toBeVisible();
  await expect(page).toHaveURL(/\/mail\/inbox$/);
  await expect(page.getByRole("link", { name: /Welcome to your mailbox/ })).toBeVisible();
}

function folder(page: Page, name: string) {
  return page.getByRole("list", { name: "Mail folders" }).getByRole("link", { name: new RegExp(`^${name}`) });
}

test("employees read, send and reply to email in the ERP, and nobody else sees their mailbox", async ({ browser }) => {
  const bob = await browser.newPage();
  await signIn(bob, "bob@example.com");
  await connect(bob, "bob@chonryong.com");

  const alice = await browser.newPage();
  await signIn(alice, "alice@example.com");
  await connect(alice, "alice@chonryong.com");

  // The folders are in the side menu, under Mail, which opens and closes like the other groups.
  for (const name of ["Inbox", "Starred", "Sent", "Drafts"]) await expect(folder(alice, name)).toBeVisible();
  await alice.getByRole("button", { name: "Mail", exact: true }).click();
  await expect(folder(alice, "Inbox")).toHaveCount(0);
  await alice.getByRole("button", { name: "Mail", exact: true }).click();
  await expect(folder(alice, "Inbox")).toHaveText("Inbox1");
  await alice.getByRole("button", { name: "More", exact: true }).click();
  for (const name of ["Spam", "Trash", "Archive"]) await expect(folder(alice, name)).toBeVisible();
  await alice.screenshot({ path: "test-results/mail-inbox.png" });

  // Reading: the email opens in place of the list, its content in a sandboxed frame; opening it marks it read.
  await alice.getByRole("link", { name: /Welcome to your mailbox/ }).click();
  await expect(alice.getByRole("heading", { name: "Welcome to your mailbox" })).toBeVisible();
  await expect(alice.frameLocator('iframe[title="Email content"]').getByText("Mail now works in the ERP.")).toBeVisible();
  await expect(folder(alice, "Inbox")).toHaveText("Inbox");
  await alice.screenshot({ path: "test-results/mail-reading.png" });
  await alice.getByRole("link", { name: "Back to Inbox" }).click();
  await expect(alice).toHaveURL(/\/mail\/inbox$/);

  // Writing: the window at the bottom right saves a draft as you go; sending removes it.
  await alice.getByRole("button", { name: "Compose" }).click();
  await alice.getByLabel("To", { exact: true }).fill("bob@chonryong.com");
  await alice.getByLabel("Subject").fill("Project kickoff");
  await alice.getByLabel("Message").fill("Hi Bob,\n\nThe plan is attached.");
  await alice.getByLabel("Attach files").setInputFiles({ name: "plan.txt", mimeType: "text/plain", buffer: Buffer.from("step 1") });
  await expect(alice.getByRole("dialog", { name: "Project kickoff" }).getByText("plan.txt")).toBeVisible();
  await expect(alice.getByText("Draft saved")).toBeVisible({ timeout: 15_000 });
  await expect(folder(alice, "Drafts")).toHaveText("Drafts1");
  await alice.screenshot({ path: "test-results/mail-compose.png" });
  await alice.getByRole("button", { name: "Send", exact: true }).click();
  await expect(alice.getByText("Message sent")).toBeVisible();
  await expect(folder(alice, "Drafts")).toHaveText("Drafts");
  await folder(alice, "Sent").click();
  await expect(alice.getByRole("link", { name: /To: bob@chonryong\.com, Project kickoff/ })).toBeVisible();

  // Bob gets it, downloads the attachment and replies.
  await bob.getByRole("button", { name: "Refresh" }).click();
  await bob.getByRole("link", { name: /Project kickoff/ }).click();
  await expect(bob.getByText("The plan is attached.")).toBeVisible(); // plain text: no frame needed
  const download = bob.waitForEvent("download");
  await bob.getByRole("link", { name: /plan\.txt/ }).click();
  expect((await download).suggestedFilename()).toBe("plan.txt");
  await bob.getByRole("button", { name: "Reply", exact: true }).last().click();
  await expect(bob.getByLabel("Subject")).toHaveValue("Re: Project kickoff");
  await expect(bob.getByLabel("To", { exact: true })).toHaveValue(/alice@chonryong\.com/);
  await bob.getByLabel("Message").press("Control+Home");
  await bob.getByLabel("Message").pressSequentially("Got it, thanks!");
  await bob.getByRole("button", { name: "Send", exact: true }).click();
  await expect(bob.getByText("Message sent")).toBeVisible();

  // Alice sees the conversation: her email, folded, above Bob's answer.
  await folder(alice, "Inbox").click();
  await alice.getByRole("button", { name: "Refresh" }).click();
  await alice.getByRole("link", { name: /Re: Project kickoff/ }).click();
  await expect(alice.getByRole("article", { name: /Email from Bob/ })).toBeVisible();
  await alice.getByRole("button", { name: /Alice.*The plan is attached/ }).click();
  await expect(alice.getByRole("article", { name: /Email from Alice/ })).toBeVisible();
  await alice.screenshot({ path: "test-results/mail-thread.png" });

  // Archive it from there (back to the Inbox), then search finds it in Archive.
  await alice.getByRole("region", { name: "Conversation" }).getByRole("button", { name: "Archive" }).click();
  await expect(alice.getByText("Conversation moved to Archive.")).toBeVisible();
  await expect(alice).toHaveURL(/\/mail\/inbox$/);
  await alice.getByLabel("Search mail").fill("Got it");
  await alice.getByLabel("Search mail").press("Enter");
  await expect(alice).toHaveURL(/\/mail\/search\?q=Got\+it/);
  await expect(alice.getByRole("link", { name: /Re: Project kickoff/ })).toBeVisible();

  // Starring, and acting on what's selected.
  await folder(alice, "Inbox").click();
  await alice.getByRole("button", { name: "Not starred" }).first().click();
  await folder(alice, "Starred").click();
  await expect(alice.getByRole("link", { name: /Welcome to your mailbox/ })).toBeVisible();
  await alice.getByRole("checkbox", { name: "Select all" }).check();
  await expect(alice.getByText("1 selected")).toBeVisible();
  await alice.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(alice.getByText("Conversation moved to Trash.")).toBeVisible();
  await expect(alice.getByText(/No starred messages/)).toBeVisible();

  // An administrator has no way into Alice's mail: Mail shows them only their own (unconnected) mailbox.
  const admin = await browser.newPage();
  await signIn(admin, "admin@example.com");
  await admin.goto("/mail/inbox");
  await expect(admin.getByRole("heading", { name: "Connect your mailbox" })).toBeVisible();
  for (const p of [alice, bob, admin]) await p.close();
});

test("a draft is kept on the server until it is sent or discarded", async ({ browser }) => {
  const page = await browser.newPage();
  await signIn(page, "pm@example.com");
  await connect(page, "pm@chonryong.com");

  await page.getByRole("button", { name: "Compose" }).click();
  await page.getByLabel("Subject").fill("Unfinished thoughts");
  await page.getByLabel("Message").fill("To be continued");
  await page.getByRole("button", { name: "Save and close" }).click();
  await expect(page.getByText("Draft saved")).toBeVisible();

  await folder(page, "Drafts").click();
  await page.getByRole("button", { name: /Unfinished thoughts/ }).click();
  await expect(page.getByLabel("Subject")).toHaveValue("Unfinished thoughts");
  await expect(page.getByLabel("Message")).toHaveValue("To be continued");
  await page.getByRole("button", { name: "Discard draft" }).click();
  await expect(page.getByText("Draft discarded")).toBeVisible();
  await expect(page.getByText(/You don't have any saved drafts/)).toBeVisible();
  await page.close();
});

test("staff at the company domain sign in with their mailbox password, and Mail is ready", async ({ browser, playwright }) => {
  // An administrator creates the ERP user, with an ERP password the person never needs.
  const api = await playwright.request.newContext({ baseURL: test.info().project.use.baseURL });
  const res = await api.post("/api/v1/auth/login", { data: { email: "admin@example.com", password: PASSWORD } });
  const csrf = ((await res.json()) as { csrf_token: string }).csrf_token;
  const roles = (await (await api.get("/api/v1/roles")).json()) as { id: string; key: string }[];
  const created = await api.post("/api/v1/users", {
    headers: { "X-CSRF-Token": csrf },
    data: { email: "dana@chonryong.com", full_name: "Dana Mailbox", password: "erp-password-unused-1", role_ids: [roles.find((r) => r.key === "employee")!.id] },
  });
  expect(created.ok()).toBe(true);
  await api.dispose();

  // Dana signs in with her mailbox password (the pretend mail server accepts it as her mailbox's).
  const page = await browser.newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill("dana@chonryong.com");
  await page.getByLabel("Password").fill("dana-mailbox-pass-1");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/dashboard/);

  // Mail is connected already: opening it, her inbox is there (copied the first time Mail is opened), and then her
  // folders are under Mail in the side menu.
  await page.getByRole("link", { name: "Mail", exact: true }).click();
  await expect(folder(page, "Inbox")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole("heading", { name: "Connect your mailbox" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: /Welcome to your mailbox/ })).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Mail settings" }).click();
  await expect(page.getByText("This mailbox connects when you sign in to the ERP")).toBeVisible();
  await expect(page.getByRole("button", { name: "Remove mailbox" })).toHaveCount(0);
  await page.screenshot({ path: "test-results/mail-sign-in.png", fullPage: true });
  await page.close();
});
