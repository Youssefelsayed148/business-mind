/**
 * Phase C client parity fixes from the A2 walk (docs/A2-WALK.md), with a MOCKED API
 * (tests/meta-fixtures.ts) and, for WhatsApp connect, a stubbed Facebook SDK (window.FB):
 * no database, worker, Many or Meta. It does not prove the API routes
 * (tests/test_meta_whatsapp_*.py and tests/test_pa_exit_demo.py do).
 *
 * Screenshots (scale 1) go to PC_SHOTS_DIR when it is set (docs/ui-screenshots/pc/).
 */
import { expect, test, type Page } from "@playwright/test";

import { META_TENANT, mockMetaApi } from "./meta-fixtures";

const SHOTS = process.env.PC_SHOTS_DIR;

async function shot(page: Page, name: string) {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
}

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

test("/app lists a member's organizations instead of a blank page", async ({
  page,
}) => {
  await mockMetaApi(page, { metaNative: false });
  await page.goto("/app");
  await expect(
    page.getByRole("heading", { name: "Your organizations" }),
  ).toBeVisible();
  const open = page.getByRole("link", { name: "Open Acme" });
  await expect(open).toHaveAttribute("href", `/app/${META_TENANT}`);
  await shot(page, "01-app-organizations");
  await open.click();
  await expect(page).toHaveURL(new RegExp(`/app/${META_TENANT}$`));
});

const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});

test("setup checklist breadcrumb and title say Setup, not Conversations", async ({
  page,
}) => {
  await mockMetaApi(page, {
    metaNative: false,
    extra: async (route, path) => {
      if (path !== `onboarding/${META_TENANT}`) return false;
      await route.fulfill(
        json({
          enabled: true,
          dismissed: false,
          completed: false,
          email: { verified: true, required: false },
          steps: [
            { key: "profile", status: "done", lock: null },
            { key: "channels", status: "done", lock: null },
            { key: "documents", status: "todo", lock: null },
            { key: "bot", status: "todo", lock: null },
            { key: "test", status: "todo", lock: null },
          ],
          progress: { done: 2, total: 5 },
        }),
      );
      return true;
    },
  });
  await page.goto(`/app/${META_TENANT}/setup`);
  await expect(page.getByTestId("setup-steps")).toBeVisible();
  const current = page
    .getByRole("navigation", { name: "Breadcrumb" })
    .locator('[aria-current="page"]');
  await expect(current).toHaveText("Setup");
  await expect(page).toHaveTitle("Setup · Business Mind");
  await shot(page, "02-setup-breadcrumb");
});

// --- Channels: native WhatsApp numbers ------------------------------------------------------

const URL_CHANNELS = `/app/${META_TENANT}/channels`;
const WA = `tenants/${META_TENANT}/meta/whatsapp`;

const NUMBER = {
  id: "wa-acc-1",
  connection_id: "conn-wa-1",
  bot_id: "bot-1",
  phone_number_id: "109876543210",
  whatsapp_business_account_id: "200300400500",
  display_name: "Acme support",
  display_phone_number: "+1 555-010-0199",
  status: "connected",
  connection_status: "active",
  health_status: "healthy",
  ai_enabled: true,
  opt_in_welcome_message: null,
  opt_in_keywords: null,
  opt_out_keywords: null,
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
};

type WaOptions = {
  role?: "owner" | "admin" | "viewer";
  metaNative?: boolean;
  numbers?: (typeof NUMBER)[];
  /** First answer of the accounts list, when it should fail. */
  failFirst?: number;
  calls?: string[];
  bodies?: Record<string, unknown>;
  /** Answer of connect/callback (default: the new number). */
  callback?: { status: number; code: string; message: string };
};

async function setupWhatsapp(page: Page, options: WaOptions = {}) {
  let current = options.numbers ?? [];
  let failures = options.failFirst ? 1 : 0;
  await mockMetaApi(page, {
    role: options.role ?? "admin",
    metaNative: options.metaNative ?? true,
    calls: options.calls,
    extra: async (route, path) => {
      const method = route.request().method();
      // Many proxy (flag off): empty lists, organization-wide view off.
      if (path === `many/orgs/${META_TENANT}/org-channels/accounts`) {
        await route.fulfill(
          json({ error: { code: "NOT_FOUND", message: "no" } }, 404),
        );
        return true;
      }
      if (path.startsWith(`many/orgs/${META_TENANT}/`)) {
        await route.fulfill(json([]));
        return true;
      }
      if (path === `${WA}/accounts` && method === "GET") {
        if (failures > 0) {
          failures -= 1;
          await route.fulfill(
            json(
              {
                error: {
                  code: "UNAVAILABLE",
                  message: "mocked failure",
                  request_id: "req-mock",
                },
              },
              options.failFirst,
            ),
          );
          return true;
        }
        await route.fulfill(json({ items: current }));
        return true;
      }
      if (path === `${WA}/connect/start` && method === "GET") {
        await route.fulfill(
          json({
            app_id: "app-123",
            config_id: "cfg-wa-1",
            graph_api_version: "v26.0",
            state: "state-wa",
          }),
        );
        return true;
      }
      if (path === `${WA}/connect/callback` && method === "POST") {
        if (options.bodies)
          options.bodies.callback = route.request().postDataJSON();
        if (options.callback) {
          await route.fulfill(
            json(
              {
                error: {
                  code: options.callback.code,
                  message: options.callback.message,
                  request_id: "req-mock",
                },
              },
              options.callback.status,
            ),
          );
          return true;
        }
        current = [NUMBER];
        await route.fulfill(json(NUMBER));
        return true;
      }
      if (path === `${WA}/accounts/${NUMBER.id}` && method === "DELETE") {
        current = [
          { ...NUMBER, status: "disconnected", connection_status: "paused" },
        ];
        await route.fulfill(json(current[0]));
        return true;
      }
      return false;
    },
  });
}

test("Channels with the native flag on: WhatsApp numbers with health, no Many call", async ({
  page,
}) => {
  const calls: string[] = [];
  await setupWhatsapp(page, { role: "owner", numbers: [NUMBER], calls });
  await page.goto(URL_CHANNELS);
  const panel = page.getByTestId("meta-whatsapp-numbers");
  await expect(panel).toBeVisible();
  const card = panel.getByTestId(`meta-account-${NUMBER.id}`);
  await expect(card).toContainText("Acme support · +1 555-010-0199");
  await expect(card.getByTestId("meta-health")).toHaveText("Connected");
  await expect(
    card.getByTestId(`meta-whatsapp-health-${NUMBER.id}`),
  ).toHaveText("Number health: healthy");
  await expect(card.getByTestId(`meta-whatsapp-delete-${NUMBER.id}`)).toBeVisible();
  await expect(page.getByTestId("meta-instagram-accounts")).toBeVisible();
  await expect(page.getByTestId("meta-facebook-pages")).toBeVisible();
  // The Many proxy section is gone with the native engine on.
  await expect(page.getByTestId("channels-page")).toHaveCount(0);
  await expect(page.getByText("This page is not available yet.")).toHaveCount(0);
  expect(calls.filter((call) => call.includes(" many/"))).toEqual([]);
  await shot(page, "03-channels-native-whatsapp");

  await card.getByTestId(`meta-whatsapp-disconnect-${NUMBER.id}`).click();
  await page
    .getByRole("dialog", { name: /Disconnect/ })
    .getByRole("button", { name: "Disconnect" })
    .click();
  await expect(page.getByTestId("meta-whatsapp-note")).toContainText(
    "WhatsApp number disconnected.",
  );
  expect(calls).toContain(`DELETE ${WA}/accounts/${NUMBER.id}`);
});

test("Channels WhatsApp: a viewer reads only; a failed load retries", async ({
  page,
}) => {
  await setupWhatsapp(page, { role: "viewer", numbers: [NUMBER], failFirst: 503 });
  await page.goto(URL_CHANNELS);
  const panel = page.getByTestId("meta-whatsapp-numbers");
  await panel.getByRole("button", { name: "Try again" }).click();
  const card = panel.getByTestId(`meta-account-${NUMBER.id}`);
  await expect(card).toContainText("Read only");
  await expect(card.getByTestId(`meta-whatsapp-ai-${NUMBER.id}`)).toHaveCount(0);
  await expect(
    card.getByTestId(`meta-whatsapp-disconnect-${NUMBER.id}`),
  ).toHaveCount(0);
});

test("Channels with the flag off keeps the Many sections and makes no native call", async ({
  page,
}) => {
  const calls: string[] = [];
  await setupWhatsapp(page, { metaNative: false, calls });
  await page.goto(URL_CHANNELS);
  await expect(page.getByTestId("channels-page")).toBeVisible();
  await expect(page.getByTestId("meta-whatsapp-numbers")).toHaveCount(0);
  expect(calls.filter((call) => call.includes("/meta/"))).toEqual([]);
  expect(calls).toContain(`GET many/orgs/${META_TENANT}/whatsapp/accounts`);
});

// --- WhatsApp Embedded Signup (stubbed SDK; no script from Meta is loaded) -------------------

/**
 * A stub window.FB. "finish": Meta's popup posts the number details from a facebook.com
 * origin, then login answers with a code. "cancel": the popup is closed (no code).
 */
async function stubEmbeddedSignup(page: Page, mode: "finish" | "cancel") {
  await page.addInitScript((signupMode) => {
    (window as unknown as { FB: unknown }).FB = {
      init: () => undefined,
      login: (cb: (r: unknown) => void, options: { config_id: string }) => {
        (window as unknown as { __waLoginOptions: unknown }).__waLoginOptions =
          options;
        if (signupMode === "cancel") {
          cb({ status: "unknown", authResponse: null });
          return;
        }
        const details = JSON.stringify({
          type: "WA_EMBEDDED_SIGNUP",
          event: "FINISH",
          data: { phone_number_id: "109876543210", waba_id: "200300400500" },
        });
        // From an origin that is not Meta's: must be ignored.
        window.dispatchEvent(
          new MessageEvent("message", {
            data: details.replace("109876543210", "999"),
            origin: "https://evil.example",
          }),
        );
        window.dispatchEvent(
          new MessageEvent("message", {
            data: details,
            origin: "https://www.facebook.com",
          }),
        );
        setTimeout(
          () =>
            cb({ status: "connected", authResponse: { code: "stub-es-code" } }),
          0,
        );
      },
    };
  }, mode);
}

test("WhatsApp connect: start, Embedded Signup, callback, and the number is listed", async ({
  page,
}) => {
  const calls: string[] = [];
  const bodies: Record<string, unknown> = {};
  await stubEmbeddedSignup(page, "finish");
  await setupWhatsapp(page, { calls, bodies });
  await page.goto(URL_CHANNELS);
  const panel = page.getByTestId("meta-whatsapp-numbers");
  await expect(panel.getByTestId("meta-state-empty")).toBeVisible();
  await shot(page, "04-whatsapp-connect-empty");
  await panel.getByTestId("meta-connect-whatsapp").click();
  await expect(page.getByTestId("meta-whatsapp-note")).toContainText(
    "Acme support · +1 555-010-0199 connected.",
  );
  await expect(panel.getByTestId(`meta-account-${NUMBER.id}`)).toBeVisible();
  expect(bodies.callback).toEqual({
    code: "stub-es-code",
    phone_number_id: "109876543210",
    waba_id: "200300400500",
    state: "state-wa",
  });
  expect(
    await page.evaluate(
      () => (window as unknown as { __waLoginOptions: unknown }).__waLoginOptions,
    ),
  ).toEqual({
    config_id: "cfg-wa-1",
    response_type: "code",
    override_default_response_type: true,
  });
  expect(calls).toContain(`GET ${WA}/connect/start`);
  await shot(page, "05-whatsapp-connected");
});

test("WhatsApp connect: closing signup sends nothing to the API", async ({
  page,
}) => {
  const calls: string[] = [];
  await stubEmbeddedSignup(page, "cancel");
  await setupWhatsapp(page, { calls });
  await page.goto(URL_CHANNELS);
  const panel = page.getByTestId("meta-whatsapp-numbers");
  await panel.getByTestId("meta-connect-whatsapp").click();
  await expect(page.getByTestId("meta-whatsapp-note")).toContainText(
    "WhatsApp signup was closed before it finished.",
  );
  expect(calls).not.toContain(`POST ${WA}/connect/callback`);
});

test("WhatsApp connect: the API's refusal is shown in words", async ({ page }) => {
  await stubEmbeddedSignup(page, "finish");
  await setupWhatsapp(page, {
    callback: {
      status: 409,
      code: "ASSET_ALREADY_CONNECTED",
      message:
        "This WhatsApp number is already connected to another organization.",
    },
  });
  await page.goto(URL_CHANNELS);
  await page
    .getByTestId("meta-whatsapp-numbers")
    .getByTestId("meta-connect-whatsapp")
    .click();
  await expect(page.getByTestId("meta-whatsapp-note")).toContainText(
    "already connected to another organization",
  );
});

test("WhatsApp pages without a number lead to the connect button on Channels", async ({
  page,
}) => {
  await setupWhatsapp(page);
  await page.goto(`/app/${META_TENANT}/whatsapp/contacts`);
  const open = page.getByRole("link", { name: "Open channels" });
  await expect(open).toHaveAttribute(
    "href",
    `/app/${META_TENANT}/channels#whatsapp`,
  );
  await open.click();
  await expect(
    page
      .getByTestId("meta-whatsapp-numbers")
      .getByTestId("meta-connect-whatsapp"),
  ).toBeVisible();
});

// --- One Channels page: the D-web shell page is gone ----------------------------------------
// (Its state checks moved here, against the Channels page that replaced it.)

test("the leftover /channels/native shell page is removed; Channels is in the menu", async ({
  page,
}) => {
  await setupWhatsapp(page, { numbers: [NUMBER] });
  const response = await page.goto(`${URL_CHANNELS}/native`);
  expect(response?.status()).toBe(404);
  await page.goto(URL_CHANNELS);
  const menuLink = page
    .getByRole("navigation", { name: "Workspace navigation" })
    .first()
    .getByRole("link", { name: "Channels", exact: true });
  await expect(menuLink).toHaveAttribute("href", URL_CHANNELS);
  await expect(menuLink).toHaveAttribute("aria-current", "page");
});

test("Channels WhatsApp: 403 shows the forbidden state", async ({ page }) => {
  await setupWhatsapp(page, { failFirst: 403 });
  await page.goto(URL_CHANNELS);
  await expect(
    page.getByTestId("meta-whatsapp-numbers").getByTestId("meta-state-forbidden"),
  ).toContainText("Your role cannot open this page.");
});

test("Channels at phone width: cards fit without sideways scrolling, also right-to-left", async ({
  page,
}) => {
  await setupWhatsapp(page, { role: "owner", numbers: [NUMBER] });
  await page.setViewportSize({ width: 375, height: 760 });
  await page.goto(URL_CHANNELS);
  await expect(page.getByTestId(`meta-account-${NUMBER.id}`)).toBeVisible();
  for (const dir of ["ltr", "rtl"]) {
    await page.evaluate(
      (value) => document.documentElement.setAttribute("dir", value),
      dir,
    );
    const overflow = await page.evaluate(
      () =>
        document.documentElement.scrollWidth -
        document.documentElement.clientWidth,
    );
    expect(overflow, `horizontal overflow in ${dir}`).toBeLessThanOrEqual(0);
  }
});

// --- Shell: duplicate React keys --------------------------------------------------------------

test("command palette lists Conversations and Inbox once each, no duplicate-key warning", async ({
  page,
}) => {
  // React reports duplicate keys only in development builds; the list check below holds
  // in both. Verified by hand under `next dev` too (see docs/MERGE-PROGRESS.md).
  const warnings: string[] = [];
  page.on("console", (message) => {
    if (/same key/.test(message.text())) warnings.push(message.text());
  });
  await setupWhatsapp(page, { numbers: [NUMBER] });
  await page.goto(URL_CHANNELS);
  await expect(page.getByTestId("meta-whatsapp-numbers")).toBeVisible();
  await page.getByRole("button", { name: "Open command palette" }).click();
  const options = page.getByRole("listbox", { name: "Pages" }).getByRole("option");
  await expect(options.filter({ hasText: /^\s*Conversations\s*$/ })).toHaveCount(1);
  await expect(options.filter({ hasText: /^\s*Inbox\s*$/ })).toHaveCount(1);
  const ids = await options.evaluateAll((nodes) => nodes.map((node) => node.id));
  expect(new Set(ids).size).toBe(ids.length);
  expect(warnings).toEqual([]);
});
