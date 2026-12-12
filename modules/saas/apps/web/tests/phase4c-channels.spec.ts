import { expect, test, type Page } from "@playwright/test";

import { registerAdmin, uniqueEmail } from "./e2e-helpers";

/**
 * Phase 4C: the /accounts return address; sign-in is the real API and the role comes from a
 * mocked /tenants/{id}/summary. D8: the Many channels and Facebook campaign pages these specs
 * also covered are gone (the native pages are covered by the meta-*.spec.ts files).
 */

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

async function mockRole(page: Page, tenantId: string, role: string) {
  await page.route(`**/api/v1/tenants/${tenantId}/summary`, (route) =>
    route.fulfill({
      json: {
        organization_id: tenantId,
        organization_name: "Org",
        role,
        role_cap: null,
        via_agency: false,
      },
    }),
  );
}

async function signIn(page: Page, role: string) {
  const { tenantId } = await registerAdmin(page, "p4c", {
    email: uniqueEmail("p4c"),
  });
  await mockRole(page, tenantId, role);
  return tenantId;
}

// ------------------------------------------------------------ /accounts return

test("/accounts: one organization goes to its channels page and keeps the query", async ({
  page,
}) => {
  const tenantId = await signIn(page, "admin");
  await page.goto("/accounts?connected=true&reconnected=true");
  await page.waitForURL(
    `**/app/${tenantId}/channels?connected=true&reconnected=true`,
  );
  await expect(page.getByTestId("channels-native")).toBeVisible();
});

test("/accounts: several organizations go to the organization list, query kept", async ({
  page,
}) => {
  const tenantId = await signIn(page, "admin");
  await page.route("**/api/v1/auth/me", async (route) => {
    const response = await route.fetch();
    const me = await response.json();
    const first = me.memberships[0];
    me.memberships = [
      first,
      { ...first, tenant_id: "00000000-0000-4000-8000-000000000002" },
    ];
    await route.fulfill({ response, json: me });
  });
  await page.goto("/accounts?error=oauth_failed");
  await page.waitForURL("**/app?error=oauth_failed");
  expect(tenantId).toBeTruthy();
});

test("/accounts: signed out goes to sign-in with a way back", async ({
  page,
}) => {
  await page.goto("/accounts?connected=true");
  await page.waitForURL(/\/login\?next=/);
  const next = new URL(page.url()).searchParams.get("next");
  expect(next).toBe("/accounts?connected=true");
});
