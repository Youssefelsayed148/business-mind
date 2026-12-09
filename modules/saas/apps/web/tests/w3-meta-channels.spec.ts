/**
 * W3 UI smoke with a MOCKED API (page.route): the Meta channels page shows the three
 * channels of one organization, gates actions by role, hides Instagram while Many's
 * organization-wide view is off (404), and starts a reconnect. It does not prove the API
 * (that is backend tests/test_org_channels.py).
 */
import { expect, test, type Page } from "@playwright/test";

const T = "11111111-1111-1111-1111-111111111111";
const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});

const ai = {
  enabled: false,
  cold_dm_enabled: false,
  daily_message_cap: 100,
  messages_sent_today: 0,
  handoff_after_turns: 8,
};
const IG_OK = {
  id: "ig-1",
  platform: "instagram",
  name: "acme_shop",
  status: "connected",
  health: "healthy",
  ai,
  token_expires_at: null,
  updated_at: "2026-12-01T10:00:00Z",
};
const IG_BAD = { ...IG_OK, id: "ig-2", name: "acme_old", health: "needs_reconnect" };

async function mock(
  page: Page,
  role: "admin" | "viewer",
  unified: unknown[] | null,
  calls: string[] = [],
) {
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace("/api/v1/", "");
    calls.push(`${request.method()} ${path}`);
    if (path === "auth/config") return route.fulfill(json({ self_serve_signup: true }));
    if (path === "auth/me")
      return route.fulfill(
        json({
          id: "u1",
          email: "owner@example.com",
          is_platform_staff: false,
          memberships: [
            { tenant_id: T, tenant_name: "Acme", tenant_slug: "acme", role, status: "active" },
          ],
        }),
      );
    if (path === `many/orgs/${T}/org-channels/accounts`)
      return unified === null
        ? route.fulfill(json({ error: { code: "NOT_FOUND", message: "no" } }, 404))
        : route.fulfill(json(unified));
    if (path === `many/orgs/${T}/whatsapp/accounts` || path === `many/orgs/${T}/facebook/accounts`)
      return route.fulfill(json([]));
    if (path === `many/orgs/${T}/org-channels/instagram/accounts/ig-2/reconnect`)
      return route.fulfill(json({ oauth_url: "http://127.0.0.1:1/oauth-mock" }));
    return route.fulfill(json({}));
  });
}

test("admin sees the Instagram card with health and actions", async ({ page }) => {
  await mock(page, "admin", [IG_OK, IG_BAD]);
  await page.goto(`/app/${T}/channels`);
  await expect(page.getByTestId("section-instagram")).toBeVisible();
  await expect(page.getByTestId("account-instagram-ig-1")).toContainText("acme_shop");
  await expect(page.getByTestId("account-instagram-ig-2")).toContainText("Needs reconnecting");
  await expect(page.getByTestId("reconnect-ig-2")).toBeVisible();
  await expect(page.getByTestId("reconnect-ig-1")).toHaveCount(0);
  await expect(page.getByTestId("disconnect-ig-1")).toBeVisible();
  await page.screenshot({ path: "test-results-w3/channels-admin.png", fullPage: true });
});

test("a viewer reads the list but gets no action buttons", async ({ page }) => {
  await mock(page, "viewer", [IG_OK]);
  await page.goto(`/app/${T}/channels`);
  await expect(page.getByTestId("account-instagram-ig-1")).toBeVisible();
  await expect(page.getByTestId("toggle-ai-ig-1")).toHaveCount(0);
  await expect(page.getByTestId("disconnect-ig-1")).toHaveCount(0);
  await expect(page.getByTestId("connect-instagram")).toHaveCount(0);
  await expect(page.getByText("Read only")).toBeVisible();
});

test("with Many's organization view off the Instagram card is not shown", async ({ page }) => {
  await mock(page, "admin", null);
  await page.goto(`/app/${T}/channels`);
  await expect(page.getByTestId("channels-page")).toBeVisible();
  await expect(page.getByTestId("section-instagram")).toHaveCount(0);
  await expect(page.getByTestId("section-facebook")).toBeVisible();
  await expect(page.getByTestId("section-whatsapp")).toBeVisible();
});

test("reconnect asks Many for the connection address", async ({ page }) => {
  const calls: string[] = [];
  await mock(page, "admin", [IG_BAD], calls);
  await page.goto(`/app/${T}/channels`);
  await page.getByTestId("reconnect-ig-2").click();
  await expect
    .poll(() =>
      calls.includes(`POST many/orgs/${T}/org-channels/instagram/accounts/ig-2/reconnect`),
    )
    .toBe(true);
});

test("empty organization offers one connect button to an admin", async ({ page }) => {
  await mock(page, "admin", []);
  await page.goto(`/app/${T}/channels`);
  await expect(page.getByTestId("empty-instagram")).toBeVisible();
  await expect(page.getByTestId("connect-instagram")).toBeVisible();
  await page.setViewportSize({ width: 375, height: 760 });
  await page.screenshot({ path: "test-results-w3/channels-phone.png", fullPage: true });
});
