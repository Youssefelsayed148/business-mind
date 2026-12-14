/**
 * W7 UI smoke with a MOCKED API (page.route): staff console navigation, plans and signups pages,
 * support-view banner, and the Assistant menu entry. The /platform server guard is answered by a
 * stub (see playwright.w7.config.ts). Real API behaviour is covered by the pytest suites.
 */
import { expect, test, type Page } from "@playwright/test";

const T = "22222222-2222-2222-2222-222222222222";
const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});
const ROWS = [
  { id: T, name: "Acme", slug: "acme", status: "active", plan_label: "free", bots: 1, seats: 2, messages_this_month: 150, last_activity: null },
  { id: "33333333-3333-3333-3333-333333333333", name: "Beta", slug: "beta", status: "active", plan_label: "pro", bots: 4, seats: 5, messages_this_month: 10, last_activity: "2026-12-01T10:00:00+00:00" },
];
const PLANS = {
  placeholder: true,
  plans: {
    free: { bots: 1, seats: 2, monthly_messages: 200 },
    starter: { bots: 3, seats: 5, monthly_messages: 3000 },
    pro: { bots: 10, seats: 15, monthly_messages: 15000 },
  },
};

async function mock(
  page: Page,
  opts: { staff?: boolean; member?: boolean; assistant?: "on" | "off" | "limited"; calls?: { path: string; body: unknown }[] } = {},
) {
  const staff = opts.staff ?? true;
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname.replace("/api/v1/", "");
    opts.calls?.push({ path: `${req.method()} ${path}`, body: req.postData() ? JSON.parse(req.postData()!) : null });
    if (path === "auth/config") return route.fulfill(json({ self_serve_signup: true }));
    if (path === "auth/me" || path === "platform/me")
      return route.fulfill(json({
        id: "u1", email: "s@example.com", is_platform_staff: staff,
        memberships: opts.member ? [{ tenant_id: T, tenant_name: "Acme", tenant_slug: "acme", role: "admin", status: "active" }] : [],
      }));
    if (path === "platform/tenants" && req.method() === "GET") return route.fulfill(json({ tenants: ROWS, total: 2 }));
    if (path === "platform/quotas") return route.fulfill(json(PLANS));
    if (path === `platform/tenants/${T}/plan`) return route.fulfill(json({ tenant_id: T, plan_label: "starter" }));
    if (path === `assistant/${T}/status`)
      return opts.assistant === "off"
        ? route.fulfill(json({ error: { code: "NOT_FOUND", message: "no" } }, 404))
        : route.fulfill(json({ enabled: true, data: opts.assistant !== "limited", automations: false, asks_per_hour: 30 }));
    return route.fulfill(json({}));
  });
}

test("staff navigation leads with supervision; shortcuts are collapsed but reachable", async ({ page }) => {
  await mock(page);
  await page.goto("/platform");
  const nav = page.getByRole("navigation", { name: "Platform navigation" });
  const captions = await nav.locator(".nav-caption").allTextContents();
  expect(captions.map((c) => c.replace(/[▾▴\s]+$/, "").trim())).toEqual([
    "Supervise", "Plans and limits", "Abuse and support", "Shortcuts",
  ]);
  await expect(nav.getByRole("link", { name: "Organizations" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Plans and quotas" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Members" })).toBeHidden();
  await nav.getByText("Shortcuts").click();
  for (const name of ["Create an organization", "Members", "Bots", "Change requests", "Channels"])
    await expect(nav.getByRole("link", { name, exact: true })).toBeVisible();
});

test("create form is tucked away on the landing page", async ({ page }) => {
  await mock(page);
  await page.goto("/platform");
  await expect(page.getByTestId("organization-name")).toBeHidden();
  await page.getByTestId("organization-form-toggle").click();
  await expect(page.getByTestId("organization-name")).toBeVisible();
  await page.goto("/platform?new=1");
  await expect(page.getByTestId("organization-name")).toBeVisible();
});

test("plans page shows usage against limits and changes a plan with a reason", async ({ page }) => {
  const calls: { path: string; body: unknown }[] = [];
  await mock(page, { calls });
  await page.goto("/platform/plans");
  const acme = page.getByRole("row", { name: /Acme/ });
  await expect(acme).toContainText("1 / 1");
  await expect(acme).toContainText("150 / 200");
  await acme.getByRole("button", { name: "Change plan" }).click();
  const form = page.getByRole("form", { name: "Change plan for Acme" });
  await form.getByLabel("Plan", { exact: true }).selectOption("starter");
  await form.getByLabel("Reason (audited)").fill("Upgrade agreed by email");
  await page.getByRole("button", { name: "Save plan" }).click();
  await expect(page.getByText(/updated to starter/)).toBeVisible();
  const patch = calls.find((c) => c.path.startsWith("PATCH"));
  expect(patch?.body).toEqual({ plan_label: "starter", reason: "Upgrade agreed by email" });
});

test("signups page lists newest organizations and is honest about blocked attempts", async ({ page }) => {
  await mock(page);
  await page.goto("/platform/signups");
  await expect(page.getByRole("row", { name: /Beta/ })).toContainText("pro");
  await expect(page.getByText(/not recorded yet/)).toBeVisible();
});

test("support banner shows for staff inside a client workspace they do not belong to", async ({ page }) => {
  await mock(page, { staff: true, member: false });
  await page.goto(`/app/${T}/assistant`);
  await expect(page.getByTestId("support-banner")).toContainText("logged as you");
});

test("no support banner for a normal member; assistant entry follows the API", async ({ page }) => {
  await mock(page, { staff: false, member: true, assistant: "on" });
  await page.goto(`/app/${T}/assistant`);
  await expect(page.getByTestId("support-banner")).toHaveCount(0);
  await expect(page.locator("aside.sidebar nav").getByRole("link", { name: "Assistant" })).toBeVisible();
});

test("assistant entry is absent when the feature is off", async ({ page }) => {
  await mock(page, { staff: false, member: true, assistant: "off" });
  await page.goto(`/app/${T}/assistant`);
  const nav = page.locator("aside.sidebar nav");
  await expect(nav.getByRole("link", { name: "Overview" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Assistant" })).toHaveCount(0);
});

test("assistant offers setup help to everyone and data questions only with data access", async ({ page }) => {
  await mock(page, { staff: false, member: true, assistant: "limited" });
  await page.goto(`/app/${T}/assistant`);
  await expect(page.getByRole("button", { name: "Help me get set up. What should I do first?" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Which automations are on?" })).toHaveCount(0);
  await mock(page, { staff: false, member: true, assistant: "on" });
  await page.goto(`/app/${T}/assistant`);
  await expect(page.getByRole("button", { name: "Which automations are on?" })).toBeVisible();
});
