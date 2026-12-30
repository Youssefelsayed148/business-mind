import { expect, test } from "@playwright/test";

import { loadSeed, statePath } from "./context";

// Phase 4 phone spec: the long forms, dialogs and editors work by touch on a phone.
// Names carry the project name so the two phone projects never collide on a rerun.
const project = (info: { project: { name: string } }) => info.project.name.replace("phone-", "");

async function owner(browser: import("@playwright/test").Browser, info: import("@playwright/test").TestInfo) {
  test.skip(info.project.name.startsWith("desktop"), "phone flow");
  const ctx = await browser.newContext({ ...info.project.use, storageState: statePath("owner") });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  return { ctx, page, seed: loadSeed() };
}

test("bot settings: sections fold on a phone, edit and save", async ({ browser }, info) => {
  const { ctx, page, seed } = await owner(browser, info);
  try {
    await page.goto(`/app/${seed.tenant_id}/bots/${seed.bot_id}/settings`);
    await page.getByLabel("Assistant name").fill(`Phone Assistant ${project(info)}`);
    // The Appearance section starts folded; its toggle opens it.
    const toggle = page.getByRole("button", { name: "Appearance", exact: true });
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await expect(page.locator("#appearance .field-grid")).toBeHidden();
    await toggle.click();
    await expect(page.locator("#appearance .field-grid")).toBeVisible();
    // The jump link to a folded section opens it too.
    await page.getByRole("link", { name: "Handoff", exact: true }).click();
    await expect(page.locator("#handoff .field-grid, #handoff input").first()).toBeVisible();
    await page.getByRole("button", { name: "Save settings" }).last().click();
    await expect(page.getByText("Settings saved.")).toBeVisible();
  } finally {
    await ctx.close();
  }
});

test("knowledge: choose a file and ingest it", async ({ browser }, info) => {
  const { ctx, page, seed } = await owner(browser, info);
  try {
    await page.goto(`/app/${seed.tenant_id}/bots/${seed.bot_id}/knowledge`);
    await page.locator("#knowledge-file-input").setInputFiles({
      name: `phone-${project(info)}.txt`,
      mimeType: "text/plain",
      buffer: Buffer.from(`Opening hours: every day 9 to 5. Phone test file for ${project(info)} ${Date.now()}.`),
    });
    await page.getByRole("button", { name: "Ingest files" }).click();
    await expect(page.getByText(/Ingest job queued/)).toBeVisible();
  } finally {
    await ctx.close();
  }
});

test("contacts: the create dialog is a bottom sheet and creates a contact", async ({ browser }, info) => {
  const { ctx, page, seed } = await owner(browser, info);
  try {
    await page.goto(`/app/${seed.tenant_id}/contacts`);
    await page.getByRole("button", { name: "Add contact" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    const box = await dialog.boundingBox();
    const view = page.viewportSize()!;
    expect(box!.width).toBeGreaterThanOrEqual(view.width - 1);
    expect(box!.y + box!.height).toBeGreaterThanOrEqual(view.height - 2); // sits on the bottom edge
    await dialog.getByLabel("Name").fill(`Phone Contact ${project(info)}`);
    await dialog.getByLabel("Email").fill(`phone.${project(info)}@example.com`);
    const done = page.waitForResponse((r) => /\/contacts$/.test(r.url()) && r.request().method() === "POST");
    await dialog.getByRole("button", { name: "Create contact" }).click();
    expect((await done).status()).toBeLessThan(300);
    await expect(dialog).toBeHidden();
  } finally {
    await ctx.close();
  }
});

test("automation: fill the form and create it as a draft", async ({ browser }, info) => {
  const { ctx, page, seed } = await owner(browser, info);
  try {
    await page.goto(`/app/${seed.tenant_id}/automations/new`);
    await page.getByLabel("Keywords").fill(`phone${project(info)}, price`);
    await page.getByRole("textbox", { name: "Private message", exact: true }).fill("Hello from the phone flow");
    await page.getByRole("textbox", { name: /^Name/ }).fill(`Phone automation ${project(info)}`);
    const create = page.getByRole("button", { name: "Create as draft" });
    await create.scrollIntoViewIfNeeded();
    const box = await create.boundingBox();
    expect(box!.x + box!.width).toBeLessThanOrEqual(page.viewportSize()!.width);
    await create.click();
    await expect(page).toHaveURL(/\/automations\/(?!new)/);
  } finally {
    await ctx.close();
  }
});

test("whatsapp campaign: fill the draft form and create it", async ({ browser }, info) => {
  const { ctx, page, seed } = await owner(browser, info);
  try {
    await page.goto(`/app/${seed.tenant_id}/whatsapp/campaigns/new`);
    await page.getByLabel("Campaign name").fill(`Phone campaign ${project(info)}`);
    await page.getByLabel("Template name").fill("appointment_reminder");
    await page.getByLabel("Template language").fill("en");
    const create = page.getByRole("button", { name: "Create campaign" });
    await create.scrollIntoViewIfNeeded();
    await expect(create).toBeEnabled();
    const done = page.waitForResponse((r) => /campaigns/.test(r.url()) && r.request().method() === "POST");
    await create.click();
    expect((await done).status()).toBeLessThan(300);
  } finally {
    await ctx.close();
  }
});
