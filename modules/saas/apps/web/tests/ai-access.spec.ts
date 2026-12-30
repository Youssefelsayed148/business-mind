/**
 * "AI access" on the Account page, with a MOCKED API (page.route). The token routes
 * are tested in apps/api tests/test_mcp_tokens.py.
 */
import { expect, type Page, test } from "@playwright/test";

const T1 = "11111111-1111-1111-1111-111111111111";
const T2 = "22222222-2222-2222-2222-222222222222";
const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});
const membership = (tenant_id: string, tenant_name: string) => ({
  tenant_id,
  tenant_name,
  tenant_slug: tenant_name.toLowerCase(),
  role: "admin",
});

async function mock(page: Page, opts: { off?: boolean; calls: string[] }) {
  let tokens: unknown[] = [];
  let blocked = false;
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname.replace("/api/v1/", "");
    opts.calls.push(`${req.method()} ${path}`);
    if (path === "auth/config") return route.fulfill(json({}));
    if (path === "auth/me")
      return route.fulfill(
        json({
          id: "u1",
          email: "o@example.com",
          is_platform_staff: false,
          memberships: [membership(T1, "Acme"), membership(T2, "Beta")],
        }),
      );
    if (path.startsWith("account/tokens") && opts.off)
      return route.fulfill(json({ detail: "Not Found" }, 404));
    if (path === "account/tokens" && req.method() === "POST") {
      const body = req.postDataJSON();
      const row = {
        id: "tok1",
        name: body.name,
        prefix: "bm_abcdefg",
        access_level: body.access_level,
        tenant_ids: body.tenant_ids,
        expires_at: "2027-01-18T00:00:00Z",
        created_at: "2026-12-19T00:00:00Z",
        last_used_at: null,
      };
      tokens = [row];
      return route.fulfill(json({ ...row, token: "bm_secret-once" }, 201));
    }
    if (path === "account/tokens") return route.fulfill(json(tokens));
    if (path === "account/tokens/tok1") {
      tokens = [];
      return route.fulfill({ status: 204 });
    }
    if (path === `tenants/${T1}/mcp-access`) {
      if (req.method() === "PUT") blocked = req.postDataJSON().blocked;
      return route.fulfill(json({ blocked }));
    }
    if (path === `tenants/${T2}/mcp-access`)
      return route.fulfill(json({ blocked: true }));
    if (path === `tenants/${T1}/summary`)
      return route.fulfill(json({ role: "owner" }));
    if (path === `tenants/${T2}/summary`)
      return route.fulfill(json({ role: "admin" }));
    return route.fulfill(
      json({ error: { code: "NOT_FOUND", message: "no" } }, 404),
    );
  });
}

test("create shows the token once, then it can be revoked", async ({
  page,
}) => {
  await mock(page, { calls: [] });
  await page.goto("/account");
  const panel = page.getByTestId("ai-access-panel");
  await expect(panel.getByRole("checkbox", { name: /Beta/ })).toBeDisabled();
  await panel.getByRole("button", { name: "Create token" }).click();
  await expect(panel.getByText("Give the token a name.")).toBeVisible();

  await panel.getByLabel("Token name").fill("Claude");
  await panel.getByLabel("Access level").selectOption("write");
  await panel.getByRole("checkbox", { name: "Acme", exact: true }).check();
  await panel.getByRole("button", { name: "Create token" }).click();
  await expect(panel.getByLabel("New access token")).toHaveValue(
    "bm_secret-once",
  );
  await expect(panel.getByRole("table")).toContainText("Write only");
  await panel.getByRole("button", { name: "Done" }).click();
  await expect(panel.getByLabel("New access token")).toHaveCount(0);

  await panel.getByRole("button", { name: "Revoke", exact: true }).click();
  await page.getByRole("button", { name: "Revoke token" }).click();
  await expect(panel.getByRole("table")).toHaveCount(0);
});

test("a password change reloads the token list", async ({ page }) => {
  const calls: string[] = [];
  await mock(page, { calls });
  await page.route("**/api/v1/auth/change-password", (route) =>
    route.fulfill(json({ ok: true })),
  );
  await page.goto("/account");
  await expect(page.getByTestId("ai-access-panel")).toBeVisible();
  const before = calls.filter((c) => c === "GET account/tokens").length;
  await page.getByLabel("Current password").fill("Str0ngPass!");
  await page.getByLabel("New password", { exact: true }).fill("Br4ndNewPass!");
  await page.getByLabel("Confirm new password").fill("Br4ndNewPass!");
  await page.getByRole("button", { name: "Change password" }).click();
  await expect
    .poll(() => calls.filter((c) => c === "GET account/tokens").length)
    .toBeGreaterThan(before);
});

test("only an owned organization has the switch", async ({ page }) => {
  const calls: string[] = [];
  await mock(page, { calls });
  await page.goto("/account");
  const owned = page.getByTestId("ai-access-owned");
  // One switch for the organization and one per area.
  await expect(owned.getByRole("switch")).toHaveCount(6);
  const all = owned.getByRole("switch", { name: "Allow AI access to Acme" });
  await all.click();
  await expect(all).not.toBeChecked();
  await expect(owned.getByRole("switch")).toHaveCount(1);
  await expect(
    page.getByTestId("ai-access-panel").getByRole("checkbox", { name: /Acme/ }),
  ).toBeDisabled();
  expect(calls).toContain(`PUT tenants/${T1}/mcp-access`);
});

test("nothing is shown while the feature is off", async ({ page }) => {
  const calls: string[] = [];
  await mock(page, { off: true, calls });
  await page.goto("/account");
  await expect(page.getByTestId("account-email")).toBeVisible();
  await expect.poll(() => calls.includes("GET account/tokens")).toBe(true);
  await expect(page.getByTestId("ai-access-panel")).toHaveCount(0);
  expect(calls.some((call) => call.includes("mcp-access"))).toBe(false);
});

test("a waiting request shows what will be sent and runs only when approved", async ({
  page,
}) => {
  const calls: string[] = [];
  let status = "pending";
  await mock(page, { calls });
  await page.route("**/api/v1/tenants/*/mcp-a*/**", async (route) => {
    calls.push(`${route.request().method()} approve`);
    status = "done";
    await route.fulfill(json({ status, result_code: null }));
  });
  await page.route("**/api/v1/tenants/*/mcp-actions", (route) =>
    route.fulfill(
      json(
        route.request().url().includes(T1)
          ? [
              {
                id: "a1",
                tool: "send_reply",
                description: "Send a reply to a customer.",
                arguments: { organization_id: T1, text: "Your order is ready" },
                status,
                result_code: null,
                connection: "Claude",
                requested_by: "o@example.com",
                created_at: "2026-12-19T00:00:00Z",
                expires_at: "2026-12-20T00:00:00Z",
              },
            ]
          : [],
      ),
    ),
  );
  await page.route("**/api/v1/tenants/*/mcp-activity", (route) =>
    route.fulfill(json([])),
  );
  await page.goto("/account/ai-approvals");
  const org = page.getByTestId(`ai-approvals-${T1}`);
  await expect(org).toContainText("Your order is ready");
  expect(calls).not.toContain("POST approve");

  await org.getByRole("button", { name: "Approve", exact: true }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Approve" })
    .click();
  await expect(org).toContainText("Nothing is waiting.");
  expect(calls).toContain("POST approve");
});
