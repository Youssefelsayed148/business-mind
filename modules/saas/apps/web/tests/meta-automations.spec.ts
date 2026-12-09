/**
 * D4a comment automations with a MOCKED API (tests/meta-fixtures.ts): the native list, one
 * automation's page (stats, keywords, run log) and a simulated keyword match (no send); a
 * viewer only reads; the Facebook campaigns tab points to Automations; with the flag off no
 * native automations call is made. It does not prove the API (tests/test_meta_automations_*.py).
 */
import { expect, test, type Page } from "@playwright/test";

import { META_TENANT, mockMetaApi, type MetaOrgRole } from "./meta-fixtures";

const BASE = `tenants/${META_TENANT}/meta/automations`;
const ID = "a1111111-1111-4111-8111-111111111111";

const AUTOMATION = {
  id: ID,
  platform: "facebook",
  kind: "comment_to_dm",
  account_id: "acc-fb-1",
  account_name: "Acme Store Page",
  account_external_id: "555000111",
  account_status: "connected",
  name: "Price DM",
  description: null,
  status: "active",
  enabled: true,
  target_scope: "any_post",
  target_post_id: null,
  target_post_label: null,
  target_post_url: null,
  match_type: "contains",
  message_template: "Hi {{username}}, prices: {{link}}",
  link_url: "https://example.test/p",
  cooldown_hours: 168,
  delivery_mode: "instant",
  comment_reply_enabled: false,
  comment_reply_text: null,
  follow_prompt_title: null,
  follow_prompt_description: null,
  follow_prompt_profile_url: null,
  keywords: [
    { id: "k1", keyword: "price" },
    { id: "k2", keyword: "cost" },
  ],
  stats: { triggers: 12, sent: 10, failed: 2 },
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-02T10:00:00Z",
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
    calls = [] as string[],
    bodies = [] as unknown[],
  }: {
    role?: MetaOrgRole;
    metaNative?: boolean;
    calls?: string[];
    bodies?: unknown[];
  } = {},
) {
  await mockMetaApi(page, {
    role,
    metaNative,
    calls,
    extra: async (route, path) => {
      const method = route.request().method();
      if (path === BASE && method === "GET") {
        await route.fulfill(json({ items: [AUTOMATION] }));
        return true;
      }
      if (path === `${BASE}/conflicts`) {
        await route.fulfill(json({ items: [] }));
        return true;
      }
      if (path === `${BASE}/${ID}` && method === "GET") {
        await route.fulfill(
          json({ ...AUTOMATION, comments: { sent: 10, cooldown: 3 } }),
        );
        return true;
      }
      if (path === `${BASE}/${ID}/log`) {
        await route.fulfill(
          json({
            items: [
              {
                id: "l1",
                action: "message_sent",
                created_at: "2026-12-02T10:00:00Z",
                details: {},
              },
            ],
          }),
        );
        return true;
      }
      if (path === `${BASE}/${ID}/simulate`) {
        bodies.push(route.request().postDataJSON());
        await route.fulfill(
          json({
            matched: true,
            matched_keyword: "price",
            rendered_message: "Hi Mona, prices: https://example.test/p",
            blocked_by: [],
          }),
        );
        return true;
      }
      return false;
    },
  });
}

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("native list shows comment automations", async ({ page }) => {
  await setup(page);
  await page.goto(`/app/${META_TENANT}/automations`);
  const list = page.getByTestId("automation-list");
  await expect(list).toBeVisible();
  await expect(list.getByRole("link", { name: "Price DM" })).toBeVisible();
  await expect(list).toContainText("Acme Store Page");
  await expect(list).toContainText("price, cost");
  await expect(list).toContainText("10 / 12");
  await expect(page.getByTestId(`automation-toggle-${ID}`)).toHaveText(
    "Turn off",
  );
});

test("detail page shows stats, keywords and run log", async ({ page }) => {
  await setup(page, { role: "viewer" });
  await page.goto(`/app/${META_TENANT}/automations/${ID}`);
  const detail = page.getByTestId("automation-detail");
  await expect(detail.getByRole("heading", { name: "Price DM" })).toBeVisible();
  const stats = page.getByTestId("automation-stats");
  await expect(stats).toContainText("12");
  await expect(stats).toContainText("10");
  await expect(stats).toContainText("3");
  await expect(page.getByTestId("automation-keywords")).toContainText("price");
  await expect(page.getByTestId("automation-log")).toContainText(
    "message sent",
  );
  // A viewer reads and tests but cannot change anything.
  await expect(page.getByTestId("automation-enable")).toHaveCount(0);
  await expect(page.getByTestId("automation-keyword-add")).toHaveCount(0);
});

test("simulate shows the keyword match and the message, sends nothing", async ({
  page,
}) => {
  const calls: string[] = [];
  const bodies: unknown[] = [];
  await setup(page, { calls, bodies });
  await page.goto(`/app/${META_TENANT}/automations/${ID}`);
  const form = page.getByTestId("automation-simulate");
  await form
    .getByRole("textbox", { name: "Comment", exact: true })
    .fill("What is the PRICE?");
  await form.getByRole("textbox", { name: "Commenter name" }).fill("Mona");
  await form.getByRole("button", { name: "Test" }).click();
  const result = page.getByTestId("automation-simulation");
  await expect(result).toContainText("Matches keyword price");
  await expect(result).toContainText("Hi Mona, prices: https://example.test/p");
  expect(bodies).toEqual([
    { comment_text: "What is the PRICE?", username: "Mona" },
  ]);
  const writes = calls.filter((call) => !call.startsWith("GET "));
  expect(writes).toEqual([`POST ${BASE}/${ID}/simulate`]);
});

test("facebook campaigns tab points to automations when native", async ({
  page,
}) => {
  await setup(page);
  await page.goto(`/app/${META_TENANT}/facebook/campaigns`);
  const moved = page.getByTestId("fb-campaigns-moved");
  await expect(
    moved.getByRole("link", { name: "Open Automations" }),
  ).toHaveAttribute("href", `/app/${META_TENANT}/automations`);
});

test("flag off makes no native automations call", async ({ page }) => {
  const calls: string[] = [];
  await setup(page, { metaNative: false, calls });
  await page.goto(`/app/${META_TENANT}/automations`);
  // The flag answer arrives first; the Many-backed view then loads in its place.
  await expect.poll(() => calls.includes("GET auth/config")).toBe(true);
  await page.waitForLoadState("networkidle");
  await expect(page.getByTestId("native-automations")).toHaveCount(0);
  expect(calls.filter((call) => call.includes("/meta/automations"))).toEqual(
    [],
  );
});
