/**
 * W4 UI smoke with a MOCKED API (page.route): unified Automations list, channel filter, on/off,
 * run log, role gating and the legacy fallback. The API itself is tested in backend
 * tests/test_org_automations.py.
 */
import { expect, test, type Page } from "@playwright/test";

const T = "11111111-1111-1111-1111-111111111111";
const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});
const row = (platform: string, id: string, name: string, status: string, enabled: boolean) => ({
  id, platform, kind: platform === "whatsapp" ? "outreach" : "comment_to_dm", name,
  account_id: "a1", account_name: `${platform}-acct`, status, enabled,
  triggers: 3, sent: 2, failed: 1, updated_at: "2026-12-01T10:00:00Z",
});
const ROWS = [
  row("instagram", "i1", "IG promo", "active", true),
  row("facebook", "f1", "FB promo", "paused", false),
  row("whatsapp", "w1", "WA launch", "running", true),
];
const IGACC = {
  id: "a1", platform: "instagram", name: "acme_shop", status: "connected", health: "healthy",
  ai: { enabled: false, cold_dm_enabled: false, daily_message_cap: 100, messages_sent_today: 0, handoff_after_turns: 8 },
  token_expires_at: null, updated_at: null,
};

async function mock(page: Page, role: "admin" | "viewer", unified: boolean, calls: string[] = []) {
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname.replace("/api/v1/", "");
    calls.push(`${req.method()} ${path}`);
    const m = `many/orgs/${T}/`;
    if (path === "auth/config") return route.fulfill(json({ self_serve_signup: true }));
    if (path === "auth/me")
      return route.fulfill(json({
        id: "u1", email: "o@example.com", is_platform_staff: false,
        memberships: [{ tenant_id: T, tenant_name: "Acme", tenant_slug: "acme", role, status: "active" }],
      }));
    if (path === `${m}org-channels/automations`)
      return unified ? route.fulfill(json(ROWS)) : route.fulfill(json({ error: { code: "NOT_FOUND", message: "no" } }, 404));
    if (path === `${m}org-channels/automations/conflicts`)
      return route.fulfill(json([{
        platform: "instagram", account_id: "a1", keywords: ["price"], live: true,
        automations: [{ id: "i1", name: "IG promo", status: "active" }, { id: "i2", name: "IG sale", status: "active" }],
      }]));
    if (path === `${m}org-channels/automations/instagram/i1/clone`) return route.fulfill(json({ id: "i9" }, 201));
    if (path === `${m}org-channels/accounts`) return route.fulfill(json([IGACC]));
    if (path === `${m}org-channels/automations/instagram/i1/log`)
      return route.fulfill(json([{ id: "e1", action: "dm_sent", created_at: "2026-12-01T10:00:00Z", details: null }]));
    if (path === `${m}org-channels/automations/instagram/i1/pause`) return route.fulfill(json({}));
    if (path === `${m}facebook/campaigns` || path === `${m}facebook/accounts` || path === `${m}whatsapp/accounts`)
      return route.fulfill(json([]));
    return route.fulfill(json({}));
  });
}

test("admin sees three channels with counts, filter and actions", async ({ page }) => {
  await mock(page, "admin", true);
  await page.goto(`/app/${T}/automations`);
  await expect(page.getByTestId("automations-page")).toBeVisible();
  await expect(page.getByRole("cell", { name: "IG promo", exact: true })).toBeVisible();
  await expect(page.getByText("FB promo")).toBeVisible();
  await expect(page.getByText("WA launch")).toBeVisible();
  await expect(page.getByText("3 / 2 / 1").first()).toBeVisible();
  await page.getByTestId("automations-filter-facebook").click();
  await expect(page.getByRole("cell", { name: "IG promo", exact: true })).toHaveCount(0);
  await expect(page.getByText("FB promo")).toBeVisible();
  await page.getByTestId("automations-filter-all").click();
  await page.screenshot({ path: "test-results-w4/automations-admin.png", fullPage: true });
});

test("turn off calls the Instagram pause route and run log opens", async ({ page }) => {
  const calls: string[] = [];
  await mock(page, "admin", true, calls);
  await page.goto(`/app/${T}/automations`);
  await page.getByTestId("toggle-instagram-i1").click();
  await expect.poll(() => calls.includes(`POST many/orgs/${T}/org-channels/automations/instagram/i1/pause`)).toBe(true);
  await page.getByTestId("log-instagram-i1").click();
  await expect(page.getByTestId("automation-log")).toContainText("dm sent");
});

test("a viewer reads but gets no on/off or create", async ({ page }) => {
  await mock(page, "viewer", true);
  await page.goto(`/app/${T}/automations`);
  await expect(page.getByRole("cell", { name: "IG promo", exact: true })).toBeVisible();
  await expect(page.getByTestId("toggle-instagram-i1")).toHaveCount(0);
  await expect(page.getByTestId("new-automation")).toHaveCount(0);
  await expect(page.getByTestId("log-instagram-i1")).toBeVisible();
});

test("admin can open the create form", async ({ page }) => {
  await mock(page, "admin", true);
  await page.goto(`/app/${T}/automations`);
  await page.getByTestId("new-automation").click();
  await expect(page.getByTestId("create-automation-form")).toBeVisible();
  await page.setViewportSize({ width: 375, height: 760 });
  await page.screenshot({ path: "test-results-w4/automations-phone.png", fullPage: true });
});

test("with Many's organization view off the old list still shows", async ({ page }) => {
  await mock(page, "admin", false);
  await page.goto(`/app/${T}/automations`);
  await expect(page.getByText("No automations yet")).toBeVisible();
  await expect(page.getByTestId("new-automation")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Automations", level: 1 })).toHaveCount(1);
});

test("overlap warning is shown and Duplicate calls the clone route", async ({ page }) => {
  const calls: string[] = [];
  await mock(page, "admin", true, calls);
  await page.goto(`/app/${T}/automations`);
  await expect(page.getByTestId("automation-conflicts")).toContainText("IG promo and IG sale");
  await expect(page.getByTestId("automation-conflicts")).toContainText("two messages");
  await page.getByTestId("clone-instagram-i1").click();
  await expect.poll(() => calls.includes(`POST many/orgs/${T}/org-channels/automations/instagram/i1/clone`)).toBe(true);
  await expect(page.getByTestId("clone-whatsapp-w1")).toHaveCount(0);
});

test("a viewer sees the warning but no Duplicate", async ({ page }) => {
  await mock(page, "viewer", true);
  await page.goto(`/app/${T}/automations`);
  await expect(page.getByTestId("automation-conflicts")).toBeVisible();
  await expect(page.getByTestId("clone-instagram-i1")).toHaveCount(0);
});
