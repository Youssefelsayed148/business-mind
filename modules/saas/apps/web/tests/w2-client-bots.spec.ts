/**
 * W2 UI smoke with a MOCKED API (page.route). It proves the screens render and gate by role;
 * it does not prove the API (that is tests/test_client_owned_bots.py).
 */
import { expect, test, type Page } from "@playwright/test";

const T = "11111111-1111-1111-1111-111111111111";
const B = "22222222-2222-2222-2222-222222222222";
const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});

type Caps = Record<string, boolean>;
const ADMIN: Caps = {
  client_owned: true,
  manage_bots: true,
  view_tone: true,
  edit_knowledge: true,
  use_playground: true,
  view_readiness: true,
};
const VIEWER: Caps = {
  client_owned: true,
  manage_bots: false,
  view_tone: false,
  edit_knowledge: false,
  use_playground: false,
  view_readiness: false,
};

async function mockApi(page: Page, caps: Caps, botsUsed = 0) {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname.replace(
      "/api/v1/",
      "",
    );
    if (path === "auth/config")
      return route.fulfill(
        json({ self_serve_signup: true, client_owned_bots: true }),
      );
    if (path === "auth/me")
      return route.fulfill(
        json({
          id: "u1",
          email: "owner@example.com",
          is_platform_staff: false,
          memberships: [
            {
              tenant_id: T,
              tenant_name: "Acme",
              tenant_slug: "acme",
              role: "admin",
              status: "active",
            },
          ],
        }),
      );
    if (path === `capabilities/${T}`) return route.fulfill(json(caps));
    if (path === `tenants/${T}/bots`)
      return route.fulfill(
        json([
          {
            id: B,
            name: "Support bot",
            status: "paused",
            config: {},
            tone_and_rules: null,
          },
        ]),
      );
    if (path === `tenants/${T}/quota`)
      return route.fulfill(
        json({
          placeholder: true,
          plan: "free",
          usage: { bots: botsUsed, seats: 1, contacts: 0, monthly_messages: 0 },
          limits: { bots: 1, seats: 3, contacts: 100, monthly_messages: 500 },
          warnings: [],
          measured_tokens_this_month: 0,
        }),
      );
    return route.fulfill(json({}, 200));
  });
}

test("admin sees the create-bot form on the bots list", async ({ page }) => {
  await mockApi(page, ADMIN, 0);
  await page.goto(`/app/${T}/bots`);
  await expect(page.getByTestId("create-bot-form")).toBeVisible();
  await expect(page.getByRole("button", { name: "Create bot" })).toBeDisabled();
  await page.getByLabel(/Bot name/).fill("Sales bot");
  await expect(page.getByRole("button", { name: "Create bot" })).toBeEnabled();
  await page.screenshot({
    path: "test-results-w2/bots-admin.png",
    fullPage: true,
  });
});

test("a full plan shows the assistant first and no create form", async ({
  page,
}) => {
  await mockApi(page, ADMIN, 1);
  await page.goto(`/app/${T}/bots`);
  const bots = page.locator(".bots-grid").first();
  const usage = page.getByText("Plan usage");
  await expect(bots).toBeVisible();
  await expect(usage).toBeVisible();
  await expect(page.getByTestId("create-bot-form")).toHaveCount(0);
  const botsBox = await bots.boundingBox();
  const usageBox = await usage.boundingBox();
  expect(botsBox!.y).toBeLessThan(usageBox!.y);
  await page.screenshot({
    path: "test-results-w2/bots-full-plan.png",
    fullPage: true,
  });
});

test("a viewer is told to ask an owner or admin", async ({ page }) => {
  await mockApi(page, VIEWER, 0);
  await page.goto(`/app/${T}/bots`);
  await expect(
    page.getByText("Ask an owner or admin to create bots."),
  ).toBeVisible();
  await expect(page.getByTestId("create-bot-form")).toHaveCount(0);
});

test("a viewer opening bot settings is sent back to the home page", async ({
  page,
}) => {
  await mockApi(page, VIEWER);
  await page.goto(`/app/${T}/bots/${B}/settings`);
  await expect(page).toHaveURL(new RegExp(`/app/${T}$`));
});

test("with the flag off nothing opens for a client", async ({ page }) => {
  await mockApi(page, { ...VIEWER, client_owned: false });
  await page.goto(`/app/${T}/bots`);
  await expect(page).toHaveURL(new RegExp(`/app/${T}$`));
});

test("phone width keeps the create form usable", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 760 });
  await mockApi(page, ADMIN, 0);
  await page.goto(`/app/${T}/bots`);
  await expect(page.getByTestId("create-bot-form")).toBeVisible();
  await page.screenshot({
    path: "test-results-w2/bots-phone.png",
    fullPage: true,
  });
});

test("the menu offers Bots to someone who manages them, and not otherwise", async ({
  page,
}) => {
  const link = page.getByRole("link", { name: "Bots", exact: true });
  await mockApi(page, ADMIN, 0);
  await page.goto(`/app/${T}/bots`);
  await expect(link).toBeVisible();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await mockApi(page, VIEWER, 0);
  await page.reload();
  await expect(page.getByTestId("create-bot-form")).toHaveCount(0);
  await expect(link).toHaveCount(0);
});
