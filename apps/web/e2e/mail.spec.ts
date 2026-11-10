import { expect, test, type Page } from "@playwright/test";

import { signIn } from "./helpers";

// The API runs with ERP_MAIL_BACKEND=fake (playwright.config.ts): an in-memory mail server where any address can
// sign in, and mail sent to an address that has signed in lands in its inbox.

async function connect(page: Page, email: string) {
  await page.getByRole("link", { name: "Mail", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Connect your mailbox" })).toBeVisible();
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Mailbox password").fill("mailbox-password-1");
  await page.getByRole("button", { name: "Connect mailbox" }).click();
  await expect(page.getByText("Mailbox connected")).toBeVisible();
  await expect(page.getByRole("button", { name: /Welcome to your mailbox/ })).toBeVisible();
}

test("employees read, send and reply to email in the ERP, and nobody else sees their mailbox", async ({ browser }) => {
  const bob = await browser.newPage();
  await signIn(bob, "bob@example.com");
  await connect(bob, "bob@chonryong.com");

  const alice = await browser.newPage();
  await signIn(alice, "alice@example.com");
  await connect(alice, "alice@chonryong.com");

  // Reading: the content is shown in its own sandboxed frame; opening it marks it read.
  await alice.getByRole("button", { name: /Welcome to your mailbox/ }).click();
  await expect(alice.getByRole("heading", { name: "Welcome to your mailbox" })).toBeVisible();
  await expect(alice.frameLocator('iframe[title="Email content"]').getByText("Mail now works in the ERP.")).toBeVisible();
  await expect(alice.getByLabel("Unread")).toHaveCount(0);
  await alice.screenshot({ path: "test-results/mail-reading.png", fullPage: true });

  // Sending, with an attachment and a suggested address.
  await alice.getByRole("button", { name: "New email" }).click();
  await alice.getByLabel("To", { exact: true }).fill("bob@chonryong.com");
  await alice.getByLabel("Subject").fill("Project kickoff");
  await alice.getByLabel("Message").fill("Hi Bob,\n\nThe plan is attached.");
  await alice.getByLabel("Attach files").setInputFiles({ name: "plan.txt", mimeType: "text/plain", buffer: Buffer.from("step 1") });
  await expect(alice.getByText("plan.txt")).toBeVisible();
  await alice.screenshot({ path: "test-results/mail-compose.png", fullPage: true });
  await alice.getByRole("button", { name: "Send", exact: true }).click();
  await expect(alice.getByText("Sent", { exact: true }).first()).toBeVisible();
  await alice.getByRole("button", { name: /^Sent/ }).click();
  await expect(alice.getByRole("button", { name: /Project kickoff/ })).toBeVisible();

  // Bob gets it, downloads the attachment and replies.
  await bob.getByRole("button", { name: "Refresh" }).click();
  await bob.getByRole("button", { name: /Project kickoff/ }).click();
  await expect(bob.getByText("The plan is attached.")).toBeVisible(); // plain text: no frame needed
  const download = bob.waitForEvent("download");
  await bob.getByRole("link", { name: /plan\.txt/ }).click();
  expect((await download).suggestedFilename()).toBe("plan.txt");
  await bob.getByRole("button", { name: "Reply", exact: true }).click();
  await expect(bob.getByLabel("Subject")).toHaveValue("Re: Project kickoff");
  await expect(bob.getByLabel("To", { exact: true })).toHaveValue(/alice@chonryong\.com/);
  await bob.getByLabel("Message").press("Control+Home");
  await bob.getByLabel("Message").pressSequentially("Got it, thanks!");
  await bob.getByRole("button", { name: "Send", exact: true }).click();
  await expect(bob.getByText("Sent", { exact: true }).first()).toBeVisible();

  await alice.getByRole("button", { name: /^Inbox/ }).click();
  await alice.getByRole("button", { name: "Refresh" }).click();
  await alice.getByRole("button", { name: /Re: Project kickoff/ }).click();
  await expect(alice.getByText("In this conversation")).toBeVisible();
  await alice.screenshot({ path: "test-results/mail-thread.png", fullPage: true });

  // Archive, then search finds it there.
  await alice.getByRole("article", { name: "Email" }).getByRole("button", { name: "Archive" }).click();
  await expect(alice.getByText("Moved to Archive")).toBeVisible();
  await alice.getByLabel("Search mail").fill("Got it");
  await alice.getByLabel("Search mail").press("Enter");
  await expect(alice.getByRole("button", { name: /Re: Project kickoff/ })).toBeVisible();

  // An administrator has no way into Alice's mail: Mail shows them only their own (unconnected) mailbox.
  const admin = await browser.newPage();
  await signIn(admin, "admin@example.com");
  await admin.goto("/mail");
  await expect(admin.getByRole("heading", { name: "Connect your mailbox" })).toBeVisible();
  for (const p of [alice, bob, admin]) await p.close();
});
