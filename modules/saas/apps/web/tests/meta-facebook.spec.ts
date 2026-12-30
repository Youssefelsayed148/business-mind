/**
 * D3a Facebook Pages with a MOCKED API (tests/meta-fixtures.ts) and a stubbed Facebook SDK
 * (window.FB): connect runs start, login and callback; a Page owned elsewhere is named;
 * disconnect asks first; a viewer only reads; with the flag off the page says it is not
 * available (D8: no Many view any more). It does not prove the API routes
 * (tests/test_meta_facebook_*.py do).
 */
import { expect, test, type Page, type Route } from "@playwright/test";

import { META_TENANT, mockMetaApi, type MetaOrgRole } from "./meta-fixtures";

const URL_PAGES = `/app/${META_TENANT}/facebook/pages`;
const BASE = `tenants/${META_TENANT}/meta/facebook`;

const PAGE = {
  id: "fb-acc-1",
  connection_id: "conn-1",
  bot_id: "bot-1",
  page_id: "556677889900",
  page_name: "Acme Store Page",
  status: "connected",
  connection_status: "active",
  health_status: "healthy",
  ai_enabled: true,
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
};

const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});

async function setup(
  page: Page,
  {
    role = "admin",
    metaNative = true,
    pages = [] as (typeof PAGE)[],
    calls = [] as string[],
  }: {
    role?: MetaOrgRole;
    metaNative?: boolean;
    pages?: (typeof PAGE)[];
    calls?: string[];
  } = {},
) {
  let current = pages;
  // A stub SDK: login answers with a user token at once; no script from Meta is loaded.
  await page.addInitScript(() => {
    (window as unknown as { FB: unknown }).FB = {
      init: () => undefined,
      login: (cb: (r: unknown) => void) =>
        cb({
          status: "connected",
          authResponse: { accessToken: "stub-user-token" },
        }),
    };
  });
  await mockMetaApi(page, {
    role,
    metaNative,
    calls,
    extra: async (route: Route, path: string) => {
      const method = route.request().method();
      if (path === `${BASE}/pages` && method === "GET") {
        await route.fulfill(json({ items: current }));
        return true;
      }
      if (path === `${BASE}/connect/start`) {
        await route.fulfill(
          json({
            app_id: "app-123",
            config_id: "cfg-1",
            graph_api_version: "v26.0",
            state: "state-abc",
          }),
        );
        return true;
      }
      if (path === `${BASE}/connect/callback`) {
        const body = route.request().postDataJSON() as Record<string, string>;
        expect(body).toEqual({
          access_token: "stub-user-token",
          state: "state-abc",
        });
        current = [PAGE];
        await route.fulfill(
          json({
            connected: [PAGE],
            conflicts: [
              { page_id: "667788990011", page_name: "Other Org Page" },
            ],
          }),
        );
        return true;
      }
      if (path === `${BASE}/pages/${PAGE.id}` && method === "DELETE") {
        current = [
          { ...PAGE, status: "disconnected", connection_status: "paused" },
        ];
        await route.fulfill(json(current[0]));
        return true;
      }
      return false;
    },
  });
}

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

test("admin connects Pages: start, login, callback, and the taken Page is named", async ({
  page,
}) => {
  const calls: string[] = [];
  await setup(page, { calls });
  await page.goto(URL_PAGES);
  const panel = page.getByTestId("meta-facebook-pages");
  await expect(panel.getByTestId("meta-state-empty")).toBeVisible();
  await panel.getByTestId("meta-connect-facebook").click();
  await expect(page.getByTestId("meta-facebook-note")).toContainText(
    "1 Page connected.",
  );
  await expect(page.getByTestId("meta-facebook-note")).toContainText(
    "Other Org Page",
  );
  await expect(page.getByTestId(`meta-account-${PAGE.id}`)).toContainText(
    "Acme Store Page",
  );
  expect(calls).toContain(`GET ${BASE}/connect/start`);
  expect(calls).toContain(`POST ${BASE}/connect/callback`);
});

test("disconnect asks first, then the Page shows disconnected", async ({
  page,
}) => {
  const calls: string[] = [];
  await setup(page, { pages: [PAGE], calls });
  await page.goto(URL_PAGES);
  const card = page.getByTestId(`meta-account-${PAGE.id}`);
  await card.getByTestId(`meta-facebook-disconnect-${PAGE.id}`).click();
  expect(calls).not.toContain(`DELETE ${BASE}/pages/${PAGE.id}`);
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Disconnect" })
    .click();
  await expect(page.getByTestId("meta-facebook-note")).toContainText(
    "Facebook Page disconnected.",
  );
  expect(calls).toContain(`DELETE ${BASE}/pages/${PAGE.id}`);
  // Admin is not Owner: no permanent delete.
  await expect(page.getByTestId(`meta-facebook-delete-${PAGE.id}`)).toHaveCount(
    0,
  );
});

test("a viewer reads the Pages without any action", async ({ page }) => {
  await setup(page, { role: "viewer", pages: [PAGE] });
  await page.goto(URL_PAGES);
  const card = page.getByTestId(`meta-account-${PAGE.id}`);
  await expect(card).toContainText("Acme Store Page");
  await expect(card).toContainText("Read only");
  await expect(
    page.getByTestId(`meta-facebook-disconnect-${PAGE.id}`),
  ).toHaveCount(0);
  await expect(page.getByTestId("meta-connect-facebook")).toHaveCount(0);
});

test("flag off: the page says it is not available and makes no Many call", async ({
  page,
}) => {
  const calls: string[] = [];
  await setup(page, { metaNative: false, calls });
  await page.goto(URL_PAGES);
  await expect(
    page.getByRole("heading", { name: "Facebook Pages" }),
  ).toBeVisible();
  await expect(page.getByTestId("meta-state-not_available")).toBeVisible();
  expect(calls.filter((call) => call.includes(" many"))).toEqual([]);
});
