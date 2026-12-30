import { expect, test } from "@playwright/test";

import { loadSeed, statePath } from "./context";

// Phase 2 phone spec: every inbox action the desktop has, done by touch on a phone.
// Each phone project uses its own seeded conversation so a rerun of the second project never
// meets state left by the first. Runs on a throwaway database only (see docs/MOBILE-HARNESS.md).
test("inbox thread: reply, note, take over, return to AI, assign, tag, contact, resolve", async ({ browser }, info) => {
  test.skip(info.project.name.startsWith("desktop"), "phone flow");
  const seed = loadSeed();
  const index = info.project.name === "phone-360" ? 3 : 4;
  const id = seed.conversation_ids[index];
  test.skip(!id, "no seeded conversation");

  const ctx = await browser.newContext({ ...info.project.use, storageState: statePath("owner") });
  const page = await ctx.newPage();
  try {
    await page.goto(`/app/${seed.tenant_id}/inbox/${id}`);
    const mode = page.getByTestId("inbox-mode");
    await expect(mode).toBeVisible();

    // One-line header and a composer pinned inside the screen.
    const vh = page.viewportSize()!.height;
    const head = await page.locator(".conversation-head").boundingBox();
    expect(head!.height).toBeLessThan(120);
    const composer = await page.locator(".unified-composer").boundingBox();
    expect(composer!.y + composer!.height).toBeLessThanOrEqual(vh + 1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
      page.viewportSize()!.width,
    );

    // Take over (if the assistant is answering), then reply.
    if ((await mode.innerText()).includes("AI")) {
      await page.getByRole("button", { name: "Take over" }).first().click();
      await expect(mode).toContainText("Human");
    }
    await page.getByRole("textbox", { name: "Reply", exact: true }).fill("Phone reply from the harness");
    await page.getByRole("button", { name: "Send reply" }).click();
    await expect(page.locator(".chat-thread").getByText("Phone reply from the harness")).toBeVisible();

    // Internal note.
    await page.getByRole("tab", { name: /Internal note/ }).click();
    await page.getByRole("textbox", { name: "Internal note", exact: true }).fill("Phone note from the harness");
    await page.getByRole("button", { name: "Add note" }).click();
    await expect(page.locator(".chat-thread").getByText("Phone note from the harness")).toBeVisible();

    // Details sheet: assign, tag, open contact.
    const toggle = page.getByRole("button", { name: "Show conversation details" });
    await toggle.click();
    const sheet = page.getByRole("complementary", { name: "Conversation details" });
    await expect(sheet).toBeVisible();
    const sheetBox = await sheet.boundingBox();
    expect(sheetBox!.y + sheetBox!.height).toBeLessThanOrEqual(vh + 1);
    const options = await sheet.getByLabel("Assignee").locator("option").allTextContents();
    expect(options.length).toBeGreaterThan(1);
    await sheet.getByLabel("Assignee").selectOption({ index: 1 });
    await page.waitForLoadState("networkidle").catch(() => undefined);
    await sheet.getByLabel("Add tag").fill("phone-tag");
    await sheet.getByRole("button", { name: "Add", exact: true }).click();
    await expect(sheet.getByText("phone-tag")).toBeVisible();
    // Escape closes the sheet.
    await page.keyboard.press("Escape");
    await expect(sheet).toBeHidden();

    // Return to AI, then open the contact from the sheet.
    await page.getByRole("button", { name: "Return to AI" }).click();
    await expect(mode).toContainText("AI");
    await toggle.click();
    const profile = page.getByRole("link", { name: /View contact details/ });
    if (await profile.count()) {
      await profile.click();
      await expect(page).toHaveURL(/\/contacts\//);
      await page.goBack();
    }

    // Resolve from the details sheet (phones keep the header to Back, name, main action, details).
    await toggle.click();
    await page.getByRole("button", { name: "Resolve conversation" }).click();
    await expect(page.getByTestId("inbox-status")).toContainText(/resolved/i);
  } finally {
    await ctx.close();
  }
});
