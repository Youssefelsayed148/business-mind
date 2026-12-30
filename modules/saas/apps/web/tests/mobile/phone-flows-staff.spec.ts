import { expect, test, type Page } from "@playwright/test";

import { statePath } from "./context";

// Phase 6 phone spec: the staff console works from a phone. Each phone project uses its own
// names so reruns on the same database do not collide.

const tag = (name: string) => (name === "phone-360" ? "p360" : "p430");

async function staff(browser: import("@playwright/test").Browser, info: import("@playwright/test").TestInfo) {
  test.skip(info.project.name.startsWith("desktop"), "phone flow");
  const ctx = await browser.newContext({ ...info.project.use, storageState: statePath("staff") });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  return { ctx, page, id: tag(info.project.name) };
}

async function insideScreen(page: Page, locator: ReturnType<Page["locator"]>) {
  await locator.scrollIntoViewIfNeeded();
  const box = await locator.boundingBox();
  expect(box).not.toBeNull();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(page.viewportSize()!.width);
}

test("staff: create an organization", async ({ browser }, info) => {
  const { ctx, page, id } = await staff(browser, info);
  try {
    const name = `Phone Org ${id} ${Date.now() % 100000}`;
    await page.goto("/platform");
    await page.getByTestId("organization-form-toggle").click();
    const field = page.getByTestId("organization-name");
    await insideScreen(page, field);
    await field.fill(name);
    await page.getByTestId("organization-plan").selectOption("starter");
    await insideScreen(page, page.getByTestId("organization-submit"));
    await page.getByTestId("organization-submit").click();
    await expect(page).toHaveURL(/\/platform\/clients\//);
    await expect(page.getByTestId("client-detail-name")).toHaveText(name);
  } finally {
    await ctx.close();
  }
});

test("staff: create a bot", async ({ browser }, info) => {
  const { ctx, page, id } = await staff(browser, info);
  try {
    await page.goto("/platform/bots");
    const select = page.locator("main").getByLabel("Organization", { exact: true }).last();
    await select.scrollIntoViewIfNeeded();
    await select.selectOption({ index: 1 });
    const name = page.getByLabel("Bot name");
    await insideScreen(page, name);
    await name.fill(`Phone Bot ${id}`);
    const submit = page.getByRole("button", { name: "Create bot" });
    await insideScreen(page, submit);
    await submit.click();
    await expect(page.getByText("Bot created — next steps")).toBeVisible();
  } finally {
    await ctx.close();
  }
});

test("staff: create a user", async ({ browser }, info) => {
  const { ctx, page, id } = await staff(browser, info);
  try {
    await page.goto("/platform/members");
    const email = page.getByRole("textbox", { name: "Email", exact: true });
    await insideScreen(page, email);
    await email.fill(`staff-flow-${id}-${Date.now() % 100000}@example.com`);
    await page.getByRole("button", { name: "Generate password" }).click();
    const submit = page.getByRole("button", { name: "Create user" });
    await insideScreen(page, submit);
    await submit.click();
    await expect(page.getByTestId("issued-password")).toBeVisible();
    await insideScreen(page, page.getByTestId("issued-password"));
  } finally {
    await ctx.close();
  }
});

test("staff: change a plan from the plan card", async ({ browser }, info) => {
  const { ctx, page, id } = await staff(browser, info);
  try {
    await page.goto("/platform/plans");
    const change = page.getByRole("button", { name: "Change plan" }).first();
    await insideScreen(page, change);
    await change.click();
    const reason = page.getByLabel("Reason (audited)");
    await insideScreen(page, reason);
    await page.getByLabel("Plan", { exact: true }).selectOption(id === "p360" ? "pro" : "business");
    await reason.fill(`Phone plan check ${id}`);
    const save = page.getByRole("button", { name: "Save plan" });
    await insideScreen(page, save);
    await save.click();
    await expect(page.getByText(/updated to (pro|business)/)).toBeVisible();
  } finally {
    await ctx.close();
  }
});
