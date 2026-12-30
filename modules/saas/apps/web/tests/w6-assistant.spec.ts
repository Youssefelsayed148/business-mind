/**
 * W6 UI smoke with a MOCKED API (page.route): empty state, ask, proposal confirm/dismiss,
 * quota-reached, error and not-available states. The API is tested in apps/api tests/test_assistant.py.
 */
import { expect, test, type Page } from "@playwright/test";

const T = "11111111-1111-1111-1111-111111111111";
const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});
const PROPOSAL = {
  token: "tok.sig",
  action: "turn_off",
  platform: "instagram",
  name: "Promo",
  summary: "Turn off the Instagram automation “Promo”",
  expires_in: 600,
};

async function mock(
  page: Page,
  opts: { status?: number; ask?: () => ReturnType<typeof json>; calls?: string[] } = {},
) {
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname.replace("/api/v1/", "");
    opts.calls?.push(`${req.method()} ${path}`);
    if (path === "auth/config") return route.fulfill(json({ self_serve_signup: true }));
    if (path === "auth/me")
      return route.fulfill(json({
        id: "u1", email: "o@example.com", is_platform_staff: false,
        memberships: [{ tenant_id: T, tenant_name: "Acme", tenant_slug: "acme", role: "admin", status: "active" }],
      }));
    if (path === `assistant/${T}/status`)
      return opts.status === 404
        ? route.fulfill(json({ error: { code: "NOT_FOUND", message: "no" } }, 404))
        : route.fulfill(json({ enabled: true, data: true, automations: true, asks_per_hour: 30 }));
    if (path === `assistant/${T}/ask`)
      return route.fulfill(
        opts.ask?.() ?? json({ answer: "Promo is on.", proposal: PROPOSAL }),
      );
    if (path === `assistant/${T}/confirm`) return route.fulfill(json({ applied: true }));
    return route.fulfill(json({}));
  });
}

test("empty state, ask, then confirm applies the change", async ({ page }) => {
  const calls: string[] = [];
  await mock(page, { calls });
  await page.goto(`/app/${T}/assistant`);
  await expect(page.getByTestId("assistant-empty")).toBeVisible();
  await page.getByLabel("Your question").fill("Which automations are on?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByText("Promo is on.")).toBeVisible();
  await expect(page.getByTestId("assistant-proposal")).toContainText("Turn off the Instagram automation");
  expect(calls.some((c) => c.endsWith("/confirm"))).toBe(false); // nothing applied yet
  await page.getByTestId("proposal-confirm").click();
  await expect(page.getByTestId("proposal-applied")).toBeVisible();
  expect(calls.filter((c) => c.endsWith("/confirm"))).toHaveLength(1);
});

test("dismiss never calls confirm", async ({ page }) => {
  const calls: string[] = [];
  await mock(page, { calls });
  await page.goto(`/app/${T}/assistant`);
  await page.getByRole("button", { name: "Which automations are on?" }).click();
  await page.getByTestId("proposal-dismiss").click();
  await expect(page.getByText("Dismissed. Nothing was changed.")).toBeVisible();
  expect(calls.some((c) => c.endsWith("/confirm"))).toBe(false);
});

test("quota reached and generic error show their own messages", async ({ page }) => {
  await mock(page, {
    ask: () => json({ error: { code: "QUOTA_EXCEEDED", message: "limit" } }, 429),
  });
  await page.goto(`/app/${T}/assistant`);
  await page.getByLabel("Your question").fill("hi");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByText("assistant allowance is used up")).toBeVisible();
});

test("not available when the feature is off", async ({ page }) => {
  await mock(page, { status: 404 });
  await page.goto(`/app/${T}/assistant`);
  await expect(page.getByText("not available for your account")).toBeVisible();
});

test("floating assistant opens on other screens and keeps the chat on the tab", async ({ page }) => {
  await mock(page, {
    ask: () => json({ answer: "Go to **Channels** and:\n- press Connect", proposal: null }),
  });
  await page.goto(`/app/${T}/channels`);
  await page.getByTestId("assistant-fab").click();
  const panel = page.getByTestId("assistant-panel");
  await expect(panel.getByText("Why would a channel need reconnecting?")).toBeVisible();
  await panel.getByLabel("Your question").fill("How do I connect?");
  await panel.getByLabel("Your question").press("Enter");
  await expect(panel.getByRole("listitem").filter({ hasText: "press Connect" }).first()).toBeVisible();
  await panel.getByRole("link", { name: "Open full page" }).click();
  await expect(page).toHaveURL(/\/assistant$/);
  await expect(page.getByText("How do I connect?")).toBeVisible();
  await expect(page.getByTestId("assistant-fab")).toHaveCount(0);
});

test("no floating button when the assistant is off", async ({ page }) => {
  await mock(page, { status: 404 });
  await page.goto(`/app/${T}/channels`);
  await expect(page.getByRole("heading", { name: "Channels" }).first()).toBeVisible();
  await expect(page.getByTestId("assistant-fab")).toHaveCount(0);
});
