/**
 * The consent screen an assistant sends people to, with a MOCKED API. The sign-in flow
 * itself is tested in apps/api tests/test_mcp_oauth.py.
 */
import { expect, type Page, test } from "@playwright/test";

const T1 = "11111111-1111-1111-1111-111111111111";
const T2 = "22222222-2222-2222-2222-222222222222";
const QUERY =
  "client_id=bmc_x&redirect_uri=https%3A%2F%2Fclaude.ai%2Fapi%2Fmcp%2Fauth_callback" +
  "&response_type=code&code_challenge=abc&code_challenge_method=S256&state=s1&extra=no";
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

async function mock(page: Page, sent: unknown[], signedIn = true) {
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname.replace("/api/v1/", "");
    if (path === "auth/me")
      return route.fulfill(
        signedIn
          ? json({
              id: "u1",
              email: "o@example.com",
              is_platform_staff: false,
              memberships: [membership(T1, "Acme"), membership(T2, "Beta")],
            })
          : json(
              { error: { code: "UNAUTHENTICATED", message: "Sign in" } },
              401,
            ),
      );
    if (path === "account/oauth/check")
      return route.fulfill(
        json({ client_name: "Claude", redirect_host: "claude.ai" }),
      );
    if (path === `tenants/${T1}/mcp-access`)
      return route.fulfill(json({ blocked: false }));
    if (path === `tenants/${T2}/mcp-access`)
      return route.fulfill(json({ blocked: true }));
    if (path === "account/oauth/approve") {
      sent.push(req.postDataJSON());
      return route.fulfill(json({ redirect_to: "/privacy?approved=1" }));
    }
    return route.fulfill(json({}));
  });
}

test("approves read access to the chosen organizations", async ({ page }) => {
  const sent: unknown[] = [];
  await mock(page, sent);
  await page.goto(`/connect/assistant?${QUERY}`);
  const card = page.getByTestId("assistant-consent");
  await expect(card).toContainText("Claude");
  await expect(card).toContainText("claude.ai");
  await expect(card.getByLabel(/Beta/)).toBeDisabled();
  await card.getByRole("button", { name: "Allow" }).click();
  await expect(card).toContainText("Choose at least one organization.");
  await card.getByLabel("Acme").check();
  await card.getByRole("button", { name: "Allow" }).click();
  await page.waitForURL(/approved=1/);
  expect(sent).toEqual([
    {
      client_id: "bmc_x",
      redirect_uri: "https://claude.ai/api/mcp/auth_callback",
      response_type: "code",
      code_challenge: "abc",
      code_challenge_method: "S256",
      state: "s1",
      access_level: "read",
      areas: ["bots", "channels", "campaigns", "team"],
      tenant_ids: [T1],
    },
  ]);
});

test("asks a signed-out person to sign in and come back", async ({ page }) => {
  await mock(page, [], false);
  await page.goto(`/connect/assistant?${QUERY}`);
  const href = await page
    .getByRole("link", { name: "Sign in" })
    .getAttribute("href");
  expect(href).toContain("/login?next=%2Fconnect%2Fassistant%3Fclient_id");
});
