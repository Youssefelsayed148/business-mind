/**
 * D5c Instagram with a MOCKED API (tests/meta-fixtures.ts) and a stubbed Meta login page:
 * connect start leaves for Meta with the chosen login and the callback page posts code and
 * state once (connected, conflicts, RECONNECT_MISMATCH); the bot switch, disconnect and the
 * health notes (needs reconnecting, degraded); paged posts on the account page; the
 * Instagram automation detail (follow gate fields, post picker, `prompt_sent` label); the
 * /platform/instagram staff view; the sidebar entry; and with the flag off no native
 * Instagram call and the Many pages unchanged. It does not prove the API routes
 * (tests/test_meta_instagram_*.py and tests/test_meta_automations_*.py do).
 */
import { expect, test, type Page, type Route } from "@playwright/test";

import { META_TENANT, mockMetaApi, type MetaOrgRole } from "./meta-fixtures";

const T = `tenants/${META_TENANT}`;
const BASE = `${T}/meta/instagram`;
const AUTOMATIONS = `${T}/meta/automations`;
const URL_ACCOUNTS = `/app/${META_TENANT}/instagram/accounts`;
const META_LOGIN = "https://www.instagram.com/oauth/authorize";

const ACCOUNT = {
  id: "ig-acc-1",
  connection_id: "conn-ig-1",
  bot_id: "bot-1",
  ig_user_id: "17841400000000001",
  username: "acme_shop",
  login: "instagram",
  status: "connected",
  connection_status: "active",
  health_status: "healthy",
  health_reason: null as string | null,
  ai_enabled: true,
  token_expires_at: "2027-02-01T10:00:00Z",
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
};
const REAUTH = {
  ...ACCOUNT,
  id: "ig-acc-2",
  ig_user_id: "17841400000000002",
  username: "acme_old",
  status: "needs_reauth",
  health_status: "unhealthy",
  ai_enabled: false,
};
const DEGRADED = {
  ...ACCOUNT,
  id: "ig-acc-3",
  ig_user_id: "17841400000000003",
  username: "acme_fragile",
  health_status: "degraded",
  health_reason: "instagram_token_refresh_failed",
};

const AUTOMATION_ID = "a2222222-2222-4222-8222-222222222222";
const AUTOMATION = {
  id: AUTOMATION_ID,
  platform: "instagram",
  kind: "comment_to_dm",
  account_id: ACCOUNT.id,
  account_name: "acme_shop",
  account_external_id: ACCOUNT.ig_user_id,
  account_status: "connected",
  name: "Menu DM",
  description: null,
  status: "draft",
  enabled: false,
  target_scope: "any_post",
  target_post_id: null,
  target_post_label: null,
  target_post_url: null,
  match_type: "contains",
  message_template: "Hi {{username}}, here is the menu",
  link_url: null,
  cooldown_hours: 168,
  delivery_mode: "instant",
  comment_reply_enabled: false,
  comment_reply_text: null,
  follow_prompt_title: null,
  follow_prompt_description: null,
  follow_prompt_profile_url: null,
  keywords: [{ id: "k1", keyword: "menu" }],
  stats: { triggers: 5, sent: 3, failed: 0 },
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-02T10:00:00Z",
};

function media(id: string, label: string) {
  return {
    media_id: id,
    caption: label,
    label,
    media_type: "IMAGE",
    media_url: null,
    permalink: `https://www.instagram.com/p/${id}/`,
    thumbnail_url: null,
    timestamp: "2026-12-01T10:00:00Z",
  };
}

const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});

const failure = (status: number, code: string, message = "mocked") =>
  json({ error: { code, message, request_id: "req-mock" } }, status);

interface Setup {
  role?: MetaOrgRole;
  metaNative?: boolean;
  staff?: boolean;
  accounts?: (typeof ACCOUNT)[];
  callback?: { status: number; body: unknown };
  calls?: string[];
  bodies?: Record<string, unknown>;
}

async function setup(page: Page, options: Setup = {}) {
  const calls = options.calls ?? [];
  const bodies = options.bodies ?? {};
  let accounts = options.accounts ?? [ACCOUNT];
  let automation: Record<string, unknown> = { ...AUTOMATION };
  // Meta's login page is never contacted: a stub page stands in for it.
  await page.route("https://www.instagram.com/**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/html",
      body: "<html><body><h1>Meta login stub</h1></body></html>",
    }),
  );
  await mockMetaApi(page, {
    role: options.role ?? "admin",
    metaNative: options.metaNative ?? true,
    calls,
    extra: async (route: Route, path: string) => {
      const request = route.request();
      const method = request.method();
      const url = new URL(request.url());
      if (method !== "GET") bodies[`${method} ${path}`] = request.postDataJSON();
      if (path === "auth/me" && options.staff) {
        await route.fulfill(
          json({
            id: "staff-user",
            email: "staff@example.com",
            is_platform_staff: true,
            memberships: [],
          }),
        );
        return true;
      }
      if (path.startsWith("platform/tenants")) {
        await route.fulfill(
          json({
            tenants: [
              {
                id: META_TENANT,
                name: "Acme",
                slug: "acme",
                status: "active",
                plan_label: "business",
              },
            ],
            total: 1,
          }),
        );
        return true;
      }
      if (path === `${T}/summary` && options.staff) {
        await route.fulfill(json({ role: "platform_staff" }));
        return true;
      }
      if (path === `${BASE}/accounts` && method === "GET") {
        await route.fulfill(json({ items: accounts }));
        return true;
      }
      if (path === `${BASE}/connect/start`) {
        const login = url.searchParams.get("login") ?? "unified";
        bodies[`START ${url.search}`] = true;
        await route.fulfill(
          json({
            login,
            authorize_url: `${META_LOGIN}?client_id=app&state=state-1`,
            state: "state-1",
          }),
        );
        return true;
      }
      if (path === `${BASE}/connect/callback`) {
        const answer = options.callback ?? {
          status: 200,
          body: {
            connected: [ACCOUNT],
            conflicts: [{ ig_user_id: "178414999", username: "taken_shop" }],
          },
        };
        await route.fulfill(json(answer.body, answer.status));
        return true;
      }
      const item = path.match(new RegExp(`^${BASE}/accounts/([^/]+)(/.*)?$`));
      if (item) {
        const [, id, rest = ""] = item;
        const current = accounts.find((a) => a.id === id);
        if (!current) {
          await route.fulfill(failure(404, "NOT_FOUND"));
          return true;
        }
        if (rest === "/ai-settings" && method === "PATCH") {
          const next = {
            ...current,
            ai_enabled: Boolean(
              (request.postDataJSON() as { ai_enabled: boolean }).ai_enabled,
            ),
          };
          accounts = accounts.map((a) => (a.id === id ? next : a));
          await route.fulfill(json(next));
          return true;
        }
        if (rest === "" && method === "DELETE") {
          const next = { ...current, status: "disconnected" };
          accounts = accounts.map((a) => (a.id === id ? next : a));
          await route.fulfill(json(next));
          return true;
        }
        if (rest === "/media") {
          const after = url.searchParams.get("after");
          await route.fulfill(
            json(
              after
                ? {
                    account_id: id,
                    media: [media("m3", "Third post")],
                    next_cursor: null,
                  }
                : {
                    account_id: id,
                    media: [media("m1", "Winter menu"), media("m2", "Opening hours")],
                    next_cursor: "cursor-2",
                  },
            ),
          );
          return true;
        }
        if (rest === "" && method === "GET") {
          await route.fulfill(json(current));
          return true;
        }
      }
      if (path === AUTOMATIONS && method === "GET") {
        await route.fulfill(json({ items: [automation] }));
        return true;
      }
      if (path === `${AUTOMATIONS}/conflicts`) {
        await route.fulfill(json({ items: [] }));
        return true;
      }
      if (path === `${AUTOMATIONS}/${AUTOMATION_ID}`) {
        if (method === "PATCH")
          automation = {
            ...automation,
            ...(request.postDataJSON() as Record<string, unknown>),
          };
        await route.fulfill(
          json({ ...automation, comments: { sent: 3, prompt_sent: 2 } }),
        );
        return true;
      }
      if (path === `${AUTOMATIONS}/${AUTOMATION_ID}/log`) {
        await route.fulfill(json({ items: [] }));
        return true;
      }
      if (path === `${T}/meta/accounts`) {
        await route.fulfill(json({ accounts: [] }));
        return true;
      }
      // Many proxy (flag off pages): empty lists.
      if (path.startsWith("many/")) {
        await route.fulfill(json([]));
        return true;
      }
      return false;
    },
  });
  return { calls, bodies };
}

/** Put the record the connect start leaves in this tab (as if started here). */
async function pendingConnect(page: Page, state: string, accountId?: string) {
  await page.goto("/login");
  await page.evaluate(
    ({ state, tenant, accountId }) =>
      window.sessionStorage.setItem(
        `bm.meta.instagram.connect.${state}`,
        JSON.stringify({
          tenantId: tenant,
          accountId: accountId ?? null,
          returnTo: `/app/${tenant}/instagram/accounts`,
        }),
      ),
    { state, tenant: META_TENANT, accountId },
  );
}

test("connect offers one login only and starts Facebook Login for Business", async ({
  page,
}) => {
  const bodies: Record<string, unknown> = {};
  await setup(page, { accounts: [], bodies });
  await page.goto(URL_ACCOUNTS);
  await expect(page.getByTestId("meta-state-empty")).toBeVisible();
  // Instagram Login is hidden until Instagram accepts it for this app.
  await expect(page.getByTestId("meta-ig-login")).toHaveCount(0);
  await page.getByTestId("meta-connect-instagram").click();
  await expect
    .poll(() => Object.keys(bodies))
    .toContain("START ?login=unified");
});

test("callback posts code and state once and names conflicts", async ({
  page,
}) => {
  const calls: string[] = [];
  const bodies: Record<string, unknown> = {};
  await setup(page, { calls, bodies });
  await pendingConnect(page, "state-1");
  await page.goto("/connect/instagram?code=code-abc&state=state-1");
  await expect(page.getByTestId("meta-ig-callback-result")).toContainText(
    "1 Instagram account connected.",
  );
  await expect(page.getByTestId("meta-ig-callback-result")).toContainText(
    "@taken_shop",
  );
  await expect(page.getByTestId("meta-ig-callback-connected")).toContainText(
    "@acme_shop",
  );
  expect(bodies[`POST ${BASE}/connect/callback`]).toEqual({
    code: "code-abc",
    state: "state-1",
  });
  expect(
    calls.filter((call) => call === `POST ${BASE}/connect/callback`),
  ).toHaveLength(1);
  await page.getByTestId("meta-ig-callback-back").click();
  await page.waitForURL(new RegExp(`${URL_ACCOUNTS}$`));
});

test("callback shows RECONNECT_MISMATCH and an unknown state in words", async ({
  page,
}) => {
  await setup(page, {
    callback: {
      status: 409,
      body: {
        error: {
          code: "RECONNECT_MISMATCH",
          message: "This login does not cover the account to reconnect.",
          request_id: "req-mock",
        },
      },
    },
  });
  await pendingConnect(page, "state-1", ACCOUNT.id);
  await page.goto("/connect/instagram?code=code-abc&state=state-1");
  await expect(page.getByTestId("meta-ig-callback-error")).toContainText(
    "does not cover the account you are reconnecting",
  );
  // The record is single use: the same address again finds nothing to finish.
  await page.goto("/connect/instagram?code=code-abc&state=state-1");
  await expect(page.getByTestId("meta-ig-callback-error")).toContainText(
    "started in another browser tab or has expired",
  );
});

test("accounts list: health notes, bot switch and disconnect", async ({
  page,
}) => {
  const bodies: Record<string, unknown> = {};
  await setup(page, { accounts: [ACCOUNT, REAUTH, DEGRADED], bodies });
  await page.goto(URL_ACCOUNTS);
  const ok = page.getByTestId(`meta-account-${ACCOUNT.id}`);
  await expect(ok).toContainText("@acme_shop");
  await expect(ok.getByTestId("meta-health")).toHaveText("Connected");
  await expect(
    page.getByTestId(`meta-account-${REAUTH.id}`).getByTestId("meta-health"),
  ).toHaveText("Needs reconnecting");
  await expect(page.getByTestId(`meta-ig-attention-${REAUTH.id}`)).toContainText(
    "expired or was revoked",
  );
  await expect(
    page.getByTestId(`meta-ig-attention-${DEGRADED.id}`),
  ).toContainText("Renewing this account's access failed");
  await expect(page.getByTestId(`meta-ig-reconnect-${REAUTH.id}`)).toBeVisible();
  await expect(page.getByTestId(`meta-ig-reconnect-${DEGRADED.id}`)).toBeVisible();
  await expect(page.getByTestId(`meta-ig-reconnect-${ACCOUNT.id}`)).toHaveCount(0);

  await page.getByTestId(`meta-ig-ai-${ACCOUNT.id}`).click();
  await expect
    .poll(() => bodies[`PATCH ${BASE}/accounts/${ACCOUNT.id}/ai-settings`])
    .toEqual({ ai_enabled: false });

  await page.getByTestId(`meta-ig-disconnect-${ACCOUNT.id}`).click();
  await page.getByRole("dialog").getByRole("button", { name: "Disconnect" }).click();
  await expect(page.getByTestId("meta-instagram-note")).toContainText(
    "Instagram account disconnected.",
  );
  await expect(ok.getByTestId("meta-health")).toHaveText("Disconnected");
  expect(Object.keys(bodies)).toContain(`DELETE ${BASE}/accounts/${ACCOUNT.id}`);
});

test("reconnect starts for that account only", async ({ page }) => {
  const bodies: Record<string, unknown> = {};
  await setup(page, { accounts: [REAUTH], bodies });
  await page.goto(URL_ACCOUNTS);
  await page.getByTestId(`meta-ig-reconnect-${REAUTH.id}`).click();
  await page.waitForURL(/www\.instagram\.com\/oauth\/authorize/);
  expect(Object.keys(bodies)).toContain(
    `START ?login=instagram&account_id=${REAUTH.id}`,
  );
});

test("account page shows health and pages through posts", async ({ page }) => {
  await setup(page, { accounts: [ACCOUNT] });
  await page.goto(`${URL_ACCOUNTS}/${ACCOUNT.id}`);
  await expect(page.getByTestId("meta-ig-health")).toHaveText("Healthy");
  await expect(page.getByTestId("meta-ig-media-m1")).toContainText("Winter menu");
  await expect(page.getByTestId("meta-ig-media-m3")).toHaveCount(0);
  await page.getByTestId("meta-ig-media-more").click();
  await expect(page.getByTestId("meta-ig-media-m3")).toContainText("Third post");
  await expect(page.getByTestId("meta-ig-media-more")).toHaveCount(0);
});

test("viewer reads only", async ({ page }) => {
  await setup(page, { role: "viewer", accounts: [ACCOUNT] });
  await page.goto(URL_ACCOUNTS);
  await expect(page.getByTestId(`meta-account-${ACCOUNT.id}`)).toContainText(
    "Read only",
  );
  await expect(page.getByTestId(`meta-ig-ai-${ACCOUNT.id}`)).toHaveCount(0);
  await expect(page.getByTestId(`meta-ig-disconnect-${ACCOUNT.id}`)).toHaveCount(0);
});

test("Channels page and sidebar show native Instagram when the flag is on", async ({
  page,
}) => {
  await setup(page, { accounts: [ACCOUNT] });
  await page.goto(`/app/${META_TENANT}/channels`);
  await expect(page.getByTestId("meta-instagram-accounts")).toBeVisible();
  await expect(page.getByTestId(`meta-account-${ACCOUNT.id}`)).toBeVisible();
  await expect(page.getByTestId("section-instagram")).toHaveCount(0);
  await expect(
    page.locator(`a[href="/app/${META_TENANT}/instagram"]`).first(),
  ).toBeVisible();
});

test("Instagram automation: prompt_sent label, follow gate and post picker", async ({
  page,
}) => {
  const bodies: Record<string, unknown> = {};
  await setup(page, { bodies });
  await page.goto(`/app/${META_TENANT}/automations/${AUTOMATION_ID}`);
  await expect(page.getByTestId("automation-comments-prompt_sent")).toContainText(
    "Follow card sent, waiting for a follow",
  );
  await expect(page.getByTestId("automation-comments-prompt_sent")).toContainText(
    "2",
  );
  await page.getByTestId("automation-post-scope").selectOption("specific_post");
  await page.getByTestId("automation-post-pick").click();
  await page.getByTestId("meta-ig-pick-m2").click();
  await expect(page.getByTestId("automation-post-chosen")).toHaveText(
    "Opening hours",
  );
  await page.getByTestId("automation-delivery-mode").selectOption("follow_prompt");
  await page.getByTestId("automation-follow-title").fill("Follow us first");
  await page.getByTestId("automation-follow-description").fill("Tap after following");
  await page
    .getByTestId("automation-follow-url")
    .fill("https://instagram.com/acme_shop");
  await page.getByTestId("automation-follow-button-label").fill("تابعتكم");
  await page.getByTestId("automation-comment-reply").click();
  await page.getByTestId("automation-comment-reply-text").fill("Sent you a DM!");
  await page.getByTestId("automation-instagram-save").click();
  await expect
    .poll(() => bodies[`PATCH ${AUTOMATIONS}/${AUTOMATION_ID}`])
    .toEqual({
      target_scope: "specific_post",
      target_post_id: "m2",
      target_post_label: "Opening hours",
      target_post_url: "https://www.instagram.com/p/m2/",
      delivery_mode: "follow_prompt",
      follow_prompt_title: "Follow us first",
      follow_prompt_description: "Tap after following",
      follow_prompt_profile_url: "https://instagram.com/acme_shop",
      follow_prompt_button_label: "تابعتكم",
      follow_prompt_profile_label: null,
      comment_reply_enabled: true,
      comment_reply_text: "Sent you a DM!",
    });
  await expect(page.getByTestId("automation-delivery-mode")).toHaveValue(
    "follow_prompt",
  );
});

test("staff view of /platform/instagram/accounts on native data", async ({
  page,
}) => {
  const calls: string[] = [];
  await setup(page, { staff: true, accounts: [ACCOUNT], calls });
  await page.goto("/platform/instagram/accounts");
  await expect(page.getByTestId("staff-ig-native-accounts")).toBeVisible();
  await expect(page.getByTestId("staff-ig-choose")).toBeVisible();
  await page.getByTestId("staff-ig-org").selectOption(META_TENANT);
  await expect(page.getByTestId(`meta-account-${ACCOUNT.id}`)).toBeVisible();
  // Staff cannot log in to a client's Instagram: no connect, no reconnect.
  await expect(page.getByTestId("meta-connect-instagram")).toHaveCount(0);
  await expect(page.getByTestId(`meta-ig-ai-${ACCOUNT.id}`)).toBeVisible();
  expect(calls.filter((call) => call.includes("many/"))).toEqual([]);
});

test("staff campaigns tab lists the organization's Instagram automations", async ({
  page,
}) => {
  await setup(page, { staff: true });
  await page.goto("/platform/instagram/campaigns");
  await page.getByTestId("staff-ig-automations-org").selectOption(META_TENANT);
  await expect(page.getByTestId("automation-list")).toContainText("Menu DM");
});

test("flag off: no native Instagram call, Many pages unchanged", async ({
  page,
}) => {
  const calls: string[] = [];
  await setup(page, { metaNative: false, calls });
  await page.goto(`/app/${META_TENANT}/channels`);
  await expect(page.getByTestId("channels-page")).toBeVisible();
  await expect(page.getByTestId("meta-instagram-accounts")).toHaveCount(0);
  await expect(page.locator(`a[href="/app/${META_TENANT}/instagram"]`)).toHaveCount(0);
  await page.goto(URL_ACCOUNTS);
  await expect(page.getByTestId("meta-state-not_available")).toBeVisible();
  await page.goto("/connect/instagram?code=x&state=y");
  await expect(page.getByTestId("meta-state-not_available")).toBeVisible();
  expect(calls.filter((call) => call.includes("/meta/instagram/"))).toEqual([]);
});

test("flag off: staff Instagram pages keep the Many proxy", async ({ page }) => {
  const calls: string[] = [];
  await setup(page, { metaNative: false, staff: true, calls });
  await page.goto("/platform/instagram/accounts");
  await expect(page.getByTestId("staff-ig-native-accounts")).toHaveCount(0);
  await expect.poll(() => calls.some((call) => call.includes("many/"))).toBe(true);
  expect(calls.filter((call) => call.includes("/meta/"))).toEqual([]);
});

test("a login that shares too many accounts lets you pick one", async ({ page }) => {
  const bodies: Record<string, unknown> = {};
  await setup(page, {
    bodies,
    callback: {
      status: 429,
      body: {
        error: {
          code: "TOO_MANY_ACCOUNTS_SHARED",
          message: "This login shared more Instagram accounts than the plan allows.",
          request_id: "req-mock",
          details: {
            accounts: [
              { ig_user_id: "17841000000000001", username: "shop_one" },
              { ig_user_id: "17841000000000002", username: "shop_two" },
            ],
          },
        },
      },
    },
  });
  await pendingConnect(page, "state-1");
  await page.goto("/connect/instagram?code=code-abc&state=state-1");
  await expect(page.getByTestId("meta-ig-callback-choose")).toContainText(
    "Connect @shop_one",
  );
  await page.getByTestId("meta-ig-choose-17841000000000002").click();
  await expect
    .poll(() => Object.keys(bodies))
    .toContain("START ?login=unified&ig_user_id=17841000000000002");
});
