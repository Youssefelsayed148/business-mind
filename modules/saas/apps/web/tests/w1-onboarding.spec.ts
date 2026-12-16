/**
 * W1 UI smoke with a MOCKED API (page.route). It proves the screens render and behave; it does
 * not prove the API (that is tests/test_*.py). Screenshots: wide, phone, RTL.
 */
import { expect, test, type Page } from "@playwright/test";

const T = "11111111-1111-1111-1111-111111111111";
const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});

function steps(over: Record<string, unknown> = {}) {
  const base = [
    { key: "profile", status: "done", lock: null },
    { key: "channels", status: "todo", lock: "workspace_pending" },
    { key: "documents", status: "todo", lock: "not_available_yet" },
    { key: "bot", status: "todo", lock: null },
    { key: "test", status: "todo", lock: "not_available_yet" },
  ];
  return base.map((s) => ({ ...s, ...(over[s.key] as object) }));
}
const state = (extra: Record<string, unknown> = {}) => ({
  enabled: true,
  dismissed: false,
  completed: false,
  email: { verified: true, required: false },
  steps: steps(),
  progress: { done: 1, total: 5 },
  ...extra,
});

async function mockApi(
  page: Page,
  opts: { signup?: boolean; verified?: boolean; wizard?: boolean } = {},
) {
  const wizard = opts.wizard ?? true;
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace("/api/v1/", "");
    const method = route.request().method();
    if (path === "auth/config")
      return route.fulfill(
        json({ self_serve_signup: !!opts.signup, email_verification: true }),
      );
    if (path === "auth/me")
      return route.fulfill(
        json({
          id: "u1",
          email: "owner@example.com",
          is_platform_staff: false,
          email_verified: opts.verified ?? true,
          memberships: [
            { tenant_id: T, tenant_name: "Acme", tenant_slug: "acme", role: "admin", status: "active" },
          ],
        }),
      );
    if (path === "auth/verify-email/resend") return route.fulfill(json({ message: "ok" }));
    if (path === "auth/verify-email") {
      const body = JSON.parse(route.request().postData() ?? "{}");
      return body.token === "good-token-123456"
        ? route.fulfill(json({ email_verified: true }))
        : route.fulfill(json({ error: { code: "INVALID_VERIFICATION_TOKEN", message: "x" } }, 400));
    }
    if (path === `onboarding/${T}` && method === "GET")
      return wizard ? route.fulfill(json(state())) : route.fulfill(json({ error: { code: "NOT_FOUND", message: "x" } }, 404));
    if (path === `onboarding/${T}/steps/bot/skip`)
      return route.fulfill(
        json(state({ steps: steps({ bot: { status: method === "POST" ? "skipped" : "todo" } }) })),
      );
    if (path === `onboarding/${T}/dismiss`)
      return route.fulfill(json(state({ dismissed: true })));
    if (path.startsWith(`tenants/${T}`) || path.includes("inbox") || path.includes("quota"))
      return route.fulfill(json({}, 200));
    return route.fulfill(json({}, 200));
  });
}

test("register redirects to login while sign-up is closed", async ({ page }) => {
  await mockApi(page, { signup: false });
  await page.goto("/register?next=%2Faccept-invite%2Fabc");
  await expect(page).toHaveURL(/\/login\?next=%2Faccept-invite%2Fabc$/);
});

test("register form shows when sign-up is open", async ({ page }) => {
  await mockApi(page, { signup: true });
  await page.goto("/register");
  await expect(page.getByTestId("register-page")).toBeVisible();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText("Enter your email address and a password.")).toBeVisible();
  await page.screenshot({ path: "test-results/w1/w1-register-wide.png" });
});

test("verify-email: good token, bad token, missing token", async ({ page }) => {
  await mockApi(page);
  await page.goto("/verify-email?token=good-token-123456");
  await expect(page.getByTestId("verify-ok")).toBeVisible();
  await page.goto("/verify-email?token=wrong-token-123456");
  await expect(page.getByTestId("verify-bad")).toBeVisible();
  await page.goto("/verify-email");
  await expect(page.getByText("This link is incomplete.")).toBeVisible();
});

test("unverified banner offers a resend", async ({ page }) => {
  await mockApi(page, { verified: false });
  await page.goto(`/app/${T}/setup`);
  await expect(page.getByTestId("verify-banner")).toBeVisible();
  await page.getByRole("button", { name: "Send the link again" }).click();
  await expect(page.getByText(/new link is on its way/)).toBeVisible();
});

test("setup guide: locked steps say why, skip and dismiss work", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/app/${T}/setup`);
  await expect(page.getByTestId("setup-steps")).toBeVisible();
  await expect(page.getByTestId("setup-lock-channels")).toContainText("being prepared");
  await expect(page.getByTestId("setup-lock-documents")).toContainText("coming soon");
  await expect(page.getByTestId("setup-step-channels").getByRole("button", { name: "Open channels" })).toBeDisabled();
  await page.screenshot({ path: "test-results/w1/w1-setup-wide.png", fullPage: true });
  await page.getByTestId("setup-step-bot").getByRole("button", { name: "Skip for now" }).click();
  await expect(page.getByTestId("setup-step-bot")).toHaveAttribute("data-status", "skipped");
  await page.getByRole("button", { name: "Hide this guide" }).click();
  await expect(page.getByRole("button", { name: "Show the setup guide" })).toBeVisible();
});

test("setup guide on a phone and right-to-left", async ({ page }) => {
  await mockApi(page);
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto(`/app/${T}/setup`);
  await expect(page.getByTestId("setup-steps")).toBeVisible();
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(overflow).toBe(false);
  await page.screenshot({ path: "test-results/w1/w1-setup-phone.png", fullPage: true });
  await page.evaluate(() => document.documentElement.setAttribute("dir", "rtl"));
  await page.screenshot({ path: "test-results/w1/w1-setup-rtl.png", fullPage: true });
});

test("flag off: the guide renders nothing and no card shows", async ({ page }) => {
  await mockApi(page, { wizard: false });
  await page.goto(`/app/${T}`);
  await expect(page.getByTestId("setup-card")).toHaveCount(0);
});

test("setup steps stay in one column with the overview styles loaded", async ({
  page,
}) => {
  await mockApi(page);
  await page.goto(`/app/${T}/setup`);
  await expect(page.getByTestId("setup-steps")).toBeVisible();
  // Client-side navigation from the overview leaves its stylesheet loaded.
  await page.addStyleTag({ path: "app/overview-screen.css" });
  const columns = await page
    .getByTestId("setup-steps")
    .evaluate((list) => getComputedStyle(list).gridTemplateColumns.split(" "));
  expect(columns).toHaveLength(1);
});

test("sign-up asks for the account only", async ({ page }) => {
  await mockApi(page, { signup: true });
  await page.goto("/register");
  await expect(page.getByTestId("register-page")).toBeVisible();
  await expect(page.getByLabel("Organization name")).toHaveCount(0);
});

const CHECKS = {
  channel_whatsapp: true,
  channel_facebook: false,
  channel_instagram: false,
  tone: false,
  appearance: false,
  domain: false,
  website_chat: false,
  automation_created: true,
  automation_on: true,
  automation_ran: true,
};

test("each screen shows its own checklist, the overview sums them up", async ({ page }) => {
  await mockApi(page);
  let skipped: string[] = [];
  await page.route(`**/api/v1/onboarding/${T}**`, async (route) => {
    if (route.request().url().endsWith("/steps/channel_facebook/skip")) skipped = ["channel_facebook"];
    await route.fulfill(
      json(
        state({
          checks: CHECKS,
          skipped_items: skipped,
          bot_id: "bot-1",
          steps: steps({ channels: { lock: null } }),
        }),
      ),
    );
  });
  // The overview needs real-shaped answers for its own numbers.
  await page.route(`**/api/v1/tenants/${T}/**`, async (route) => {
    const path = new URL(route.request().url()).pathname.split(`${T}/`)[1];
    const bodies: Record<string, unknown> = {
      "inbox/counts": { open: 0, waiting_human: 0, mine: 0, unassigned: 0, unread: 0 },
      inbox: { conversations: [], total: 0 },
      bots: [],
      quota: { at_limit: [], warnings: [], limits: {}, usage: {} },
    };
    await route.fulfill(json(bodies[path] ?? {}));
  });
  await page.goto(`/app/${T}/channels`);
  const list = page.getByTestId("checklist-channels");
  await expect(list).toContainText("1 of 3 steps done");
  await list.getByTestId("check-channel_facebook").getByRole("button", { name: "Skip for now" }).click();
  await expect(list.getByTestId("check-channel_facebook")).toHaveAttribute("data-status", "skipped");
  await page.screenshot({ path: "test-results/w1/checklist-channels.png" });
  // A finished group stays off its screen.
  await page.goto(`/app/${T}/automations`);
  await expect(page.getByTestId("checklist-automations")).toHaveCount(0);
  await page.goto(`/app/${T}`);
  await expect(page.getByTestId("setup-group-channels")).toContainText("2/3");
  await expect(page.getByTestId("setup-group-website")).toContainText("0/3");
  await page.screenshot({ path: "test-results/w1/checklist-overview.png" });
});
