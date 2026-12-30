import { expect, test } from "@playwright/test";

import { loadSeed, statePath } from "./context";

// Phase 3 phone spec: actions that live in table rows on desktop work as cards on a phone.
// Each phone project uses its own seeded member (flow360 / flow430) so reruns never collide.

test("members: change a role and remove a member from their card", async ({ browser }, info) => {
  test.skip(info.project.name.startsWith("desktop"), "phone flow");
  const seed = loadSeed();
  const email = info.project.name === "phone-360" ? "flow360.mobile@example.com" : "flow430.mobile@example.com";
  const ctx = await browser.newContext({ ...info.project.use, storageState: statePath("owner") });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  try {
    await page.goto(`/app/${seed.tenant_id}/settings/members`);
    const select = page.getByLabel(`Role for ${email}`);
    await expect(select).toBeVisible();
    // The card is inside the screen: the role control and the buttons are not clipped.
    const width = page.viewportSize()!.width;
    for (const box of [await select.boundingBox(), await page.getByTestId(/^remove-/).first().boundingBox()]) {
      expect(box!.x + box!.width).toBeLessThanOrEqual(width);
    }
    await select.selectOption("agent");
    await page.getByRole("button", { name: "Save role" }).first().waitFor();
    const card = page.locator("tr", { has: page.getByLabel(`Role for ${email}`) });
    await card.getByRole("button", { name: "Save role" }).click();
    await expect(page.getByText("Role updated.")).toBeVisible();
    await card.getByRole("button", { name: "Remove" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Remove" }).click();
    await expect(page.getByLabel(`Role for ${email}`)).toHaveCount(0);
  } finally {
    await ctx.close();
  }
});

test("account: sign out other devices", async ({ browser }, info) => {
  test.skip(info.project.name.startsWith("desktop"), "phone flow");
  const ctx = await browser.newContext({ ...info.project.use, storageState: statePath("owner") });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  try {
    await page.goto("/account");
    const button = page.getByTestId("sessions-revoke");
    await button.scrollIntoViewIfNeeded();
    const box = await button.boundingBox();
    expect(box!.x + box!.width).toBeLessThanOrEqual(page.viewportSize()!.width);
    // Signing out the other devices is a one-time change per seeded database: the first phone
    // project does it, the second only checks that the control is reachable.
    if (info.project.name === "phone-360") {
      await expect(button).toBeEnabled();
      await button.click();
      await page.getByRole("dialog").getByRole("button", { name: "Sign out others" }).click();
      await expect(page.getByText(/other sessions? (was|were) signed out/i)).toBeVisible();
    }
  } finally {
    await ctx.close();
  }
});

test("staff operations: retry a failed job from its card", async ({ browser }, info) => {
  test.skip(info.project.name.startsWith("desktop"), "phone flow");
  const ctx = await browser.newContext({ ...info.project.use, storageState: statePath("staff") });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  try {
    await page.goto("/platform/operations");
    await page.getByLabel("Reason for job action").fill("Phone retry check");
    const retry = page.getByRole("button", { name: "Retry" }).first();
    await retry.scrollIntoViewIfNeeded();
    await expect(retry).toBeEnabled();
    const box = await retry.boundingBox();
    expect(box!.x + box!.width).toBeLessThanOrEqual(page.viewportSize()!.width);
    const done = page.waitForResponse((r) => /operations\/jobs\/.*\/retry/.test(r.url()) && r.request().method() === "POST");
    await retry.click();
    expect((await done).status()).toBe(200);
  } finally {
    await ctx.close();
  }
});
