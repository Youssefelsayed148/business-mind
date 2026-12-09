/**
 * D2b WhatsApp outreach with a MOCKED API (tests/meta-fixtures.ts): with `meta_native` on,
 * the contacts, templates and QR code pages and the public opt-in page call Business Mind's
 * native routes and never Many; with it off they keep calling Many. It does not prove the
 * API routes (tests/test_meta_wa_outreach_*.py do).
 */
import { expect, test, type Page, type Route } from "@playwright/test";

import { META_TENANT, mockMetaApi } from "./meta-fixtures";

const BASE = `tenants/${META_TENANT}/meta/whatsapp`;
const WA_URL = `/app/${META_TENANT}/whatsapp`;

const ACCOUNT = {
  id: "wa-acc-1",
  connection_id: "conn-1",
  bot_id: "bot-1",
  phone_number_id: "109876543210",
  whatsapp_business_account_id: "900800",
  display_name: "Acme support line",
  display_phone_number: "+1 555 0100",
  status: "connected",
  connection_status: "active",
  health_status: "healthy",
  ai_enabled: true,
  opt_in_welcome_message: null,
  opt_in_keywords: ["START"],
  opt_out_keywords: ["STOP"],
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
};

const CONTACT = {
  id: "ct-1",
  account_id: ACCOUNT.id,
  wa_id: "15550001111",
  display_name: "Dana Cohen",
  marketing_consent: "opted_in",
  consent_source: "imported_attested",
  consent_at: "2026-12-02T10:00:00Z",
  opted_out_at: null,
  created_at: "2026-12-02T10:00:00Z",
};

const TEMPLATE = {
  id: "tpl-1",
  account_id: ACCOUNT.id,
  name: "order_update",
  language: "en_US",
  category: "utility",
  status: "draft",
  components: [{ type: "BODY", text: "Hi {{1}}" }],
  meta_template_id: null,
  rejection_reason: null,
  quality_score: null,
  last_synced_at: null,
  created_at: "2026-12-02T10:00:00Z",
};

const QR = {
  id: "qr-1",
  code: "ABC123",
  label: "Table 5",
  tag: "T5",
  prefilled_message: "START T5",
  deep_link_url: "https://wa.me/message/ABC123",
  created_at: "2026-12-02T10:00:00Z",
};

const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});

interface Seen {
  calls: string[];
  bodies: Record<string, unknown>;
  uploads: string[];
}

async function setup(
  page: Page,
  metaNative = true,
  paused = false,
): Promise<Seen> {
  const seen: Seen = { calls: [], bodies: {}, uploads: [] };
  let templates = [TEMPLATE];
  let qrCodes: { [K in keyof typeof QR]: (typeof QR)[K] | null }[] = [QR];
  let contact = { ...CONTACT };
  const history: {
    id: string;
    event_type: string;
    source: string;
    evidence: Record<string, unknown>;
    actor_user_id: string;
    created_at: string;
  }[] = [
    {
      id: "ev-1",
      event_type: "import",
      source: "imported_attested",
      evidence: { filename: "list.csv" },
      actor_user_id: "meta-user",
      created_at: "2026-12-02T10:00:00Z",
    },
  ];
  await mockMetaApi(page, {
    metaNative,
    calls: seen.calls,
    extra: async (route: Route, path: string) => {
      const request = route.request();
      const method = request.method();
      const key = `${method} ${path}`;
      if (method !== "GET" && path.startsWith(BASE)) {
        const type = (await request.allHeaders())["content-type"] ?? "";
        if (type.startsWith("multipart/form-data"))
          seen.uploads.push(request.postData() ?? "");
        else seen.bodies[key] = request.postDataJSON();
      }
      if (path.startsWith("many/")) {
        // Flag off: Many serves an empty account list.
        await route.fulfill(json([]));
        return true;
      }
      const routes: Record<string, () => unknown> = {
        [`GET ${BASE}/accounts`]: () => ({ items: [ACCOUNT] }),
        [`GET ${BASE}/health`]: () => ({
          items: [
            {
              account_id: ACCOUNT.id,
              display_name: ACCOUNT.display_name,
              phone_number_id: ACCOUNT.phone_number_id,
              account_status: "connected",
              blocked_reason: paused ? "outreach_paused" : null,
              quality_rating: "GREEN",
              messaging_limit_tier: "TIER_1K",
              outreach_paused: paused,
              outreach_paused_reason: paused ? "Quality dropped to RED" : null,
              outreach_paused_at: paused ? "2026-12-03T10:00:00Z" : null,
              health_checked_at: "2026-12-03T10:00:00Z",
              health_age_seconds: 60,
              sent_recipient_count_24h: 0,
              daily_cap: 250,
              ctwa_counts_as_consent: false,
              transactional_utility_attested: false,
            },
          ],
        }),
        [`GET ${BASE}/contacts`]: () => ({
          items: [contact],
          next_cursor: null,
        }),
        [`GET ${BASE}/contacts/${CONTACT.id}`]: () => ({
          ...contact,
          consent_history: history,
        }),
        [`POST ${BASE}/contacts/${CONTACT.id}/revoke`]: () => {
          contact = {
            ...contact,
            marketing_consent: "opted_out",
            consent_source: "manual",
          };
          history.unshift({
            id: "ev-2",
            event_type: "revoke",
            source: "manual",
            evidence: { proof: "Asked by phone" },
            actor_user_id: "meta-user",
            created_at: "2026-12-03T10:00:00Z",
          });
          return contact;
        },
        [`POST ${BASE}/contacts/import`]: () => ({
          imported: 2,
          created: 1,
          deduplicated: 1,
          invalid: 0,
        }),
        [`GET ${BASE}/templates`]: () => ({ items: templates }),
        [`POST ${BASE}/templates`]: () => ({
          ...TEMPLATE,
          id: "tpl-2",
          name: "spring_offer",
        }),
        [`POST ${BASE}/templates/${TEMPLATE.id}/submit`]: () => {
          templates = [{ ...TEMPLATE, status: "pending" }];
          return templates[0];
        },
        [`POST ${BASE}/accounts/${ACCOUNT.id}/templates/sync`]: () => ({
          created: 0,
          updated: 1,
        }),
        [`GET ${BASE}/accounts/${ACCOUNT.id}/qr-codes`]: () => ({
          items: qrCodes,
        }),
        [`POST ${BASE}/accounts/${ACCOUNT.id}/qr-codes`]: () => {
          const created = { ...QR, id: "qr-2", label: "Door", tag: null };
          qrCodes = [created, ...qrCodes];
          return created;
        },
        [`DELETE ${BASE}/accounts/${ACCOUNT.id}/qr-codes/${QR.id}`]: () => {
          qrCodes = qrCodes.filter((row) => row.id !== QR.id);
          return { status: "deleted", id: QR.id };
        },
      };
      const answer = routes[key];
      if (!answer) return false;
      await route.fulfill(json(answer()));
      return true;
    },
  });
  return seen;
}

function noMany(seen: Seen) {
  expect(seen.calls.filter((call) => call.includes("many/"))).toEqual([]);
}

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

test("contacts: native list, consent history, revoke and CSV import", async ({
  page,
}) => {
  const seen = await setup(page);
  await page.goto(`${WA_URL}/contacts`);
  await expect(page.getByTestId("wa-account-select")).toContainText(
    "+1 555 0100",
  );
  const table = page.getByTestId("wa-contacts-table");
  await expect(table).toContainText("Dana Cohen");
  await expect(table).toContainText("15550001111");

  await page.getByTestId(`wa-contact-${CONTACT.id}`).click();
  const dialog = page.getByTestId("wa-contact-dialog");
  await expect(dialog.getByTestId("wa-history")).toContainText("list.csv");
  await dialog.getByLabel("Proof note").fill("Asked by phone");
  await dialog.getByTestId("wa-revoke").click();
  await page
    .getByRole("dialog", { name: "Revoke permission?" })
    .getByRole("button", { name: "Revoke" })
    .click();
  await expect
    .poll(() => seen.bodies[`POST ${BASE}/contacts/${CONTACT.id}/revoke`])
    .toEqual({ proof: "Asked by phone" });
  await expect(page.getByText("Contact opted out.")).toBeVisible();
  await expect(table).toContainText("Opted Out");
  // The ledger shows the new entry with its proof.
  if (!(await dialog.getByTestId("wa-history").isVisible()))
    await page.getByTestId(`wa-contact-${CONTACT.id}`).click();
  await expect(dialog.getByTestId("wa-history")).toContainText(
    "Asked by phone",
  );
  await page.keyboard.press("Escape");
  await expect(dialog.getByTestId("wa-history")).toBeHidden();

  await page.getByTestId("wa-import-open").click();
  await page.getByTestId("wa-import-file").setInputFiles({
    name: "list.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("phone,name\n+15550002222,Lee\n"),
  });
  await page.getByTestId("wa-import-confirm").check();
  await page.getByTestId("wa-import-submit").click();
  await expect(page.getByText("Import complete: 2 imported")).toBeVisible();
  expect(seen.uploads).toHaveLength(1);
  expect(seen.uploads[0]).toContain(ACCOUNT.id);
  expect(seen.uploads[0]).toContain("+15550002222");
  expect(seen.calls).toContain(`GET ${BASE}/contacts`);
  noMany(seen);
});

test("templates: native list, submit, sync and a new draft", async ({
  page,
}) => {
  const seen = await setup(page);
  await page.goto(`${WA_URL}/templates`);
  const card = page.getByTestId(`wa-template-${TEMPLATE.name}`);
  await expect(card).toContainText("Hi {{1}}");
  await card.getByTestId("wa-template-submit").click();
  await expect(page.getByText("Template submitted to Meta.")).toBeVisible();
  await expect(card.getByTestId("wa-template-submit")).toHaveCount(0);
  expect(seen.calls).toContain(`POST ${BASE}/templates/${TEMPLATE.id}/submit`);

  await page.getByTestId("wa-sync").click();
  await expect(page.getByText("Template statuses synced.")).toBeVisible();
  expect(seen.calls).toContain(
    `POST ${BASE}/accounts/${ACCOUNT.id}/templates/sync`,
  );

  await page.getByTestId("wa-template-new").click();
  const dialog = page.getByTestId("wa-template-dialog");
  await dialog.getByTestId("wa-template-name").fill("spring_offer");
  await dialog.getByTestId("wa-template-body").fill("Hello {{1}}");
  await dialog.getByTestId("wa-example-1").fill("Ada");
  await dialog.getByTestId("wa-template-save").click();
  await expect.poll(() => seen.bodies[`POST ${BASE}/templates`]).toBeTruthy();
  expect(seen.bodies[`POST ${BASE}/templates`]).toMatchObject({
    account_id: ACCOUNT.id,
    name: "spring_offer",
    components: [
      { type: "BODY", text: "Hello {{1}}", example: { body_text: ["Ada"] } },
    ],
  });
  noMany(seen);
});

test("QR codes: native list, create and delete; keywords come from the number", async ({
  page,
}) => {
  const seen = await setup(page);
  await page.goto(`${WA_URL}/qr-codes`);
  const list = page.getByTestId("wa-qr-list");
  await expect(list).toContainText("Table 5");
  await expect(list).toContainText("START T5");

  await page.getByTestId("wa-qr-label").fill("Door");
  await page.getByTestId("wa-qr-submit").click();
  await expect(page.getByText("QR code created.")).toBeVisible();
  await expect(list).toContainText("Door");
  expect(seen.bodies[`POST ${BASE}/accounts/${ACCOUNT.id}/qr-codes`]).toEqual({
    label: "Door",
    tag: null,
  });

  await page.getByTestId(`wa-qr-delete-${QR.id}`).click();
  await page.getByRole("button", { name: "Delete QR code" }).click();
  await expect(page.getByText("QR code deleted.")).toBeVisible();
  await expect(list).not.toContainText("Table 5");
  expect(seen.calls).toContain(
    `DELETE ${BASE}/accounts/${ACCOUNT.id}/qr-codes/${QR.id}`,
  );
  noMany(seen);
});

test("a paused number shows the native banner that links to native campaigns", async ({
  page,
}) => {
  const seen = await setup(page, true, true);
  await page.goto(`${WA_URL}/contacts`);
  const banner = page.getByTestId("wa-paused");
  await expect(banner).toContainText("Quality dropped to RED");
  await expect(page.getByTestId("wa-resume-open")).toHaveAttribute(
    "href",
    `${WA_URL}/campaigns`,
  );
  expect(seen.calls).toContain(`GET ${BASE}/health`);
  noMany(seen);
});

test("flag off keeps the Many pages and makes no native outreach call", async ({
  page,
}) => {
  const seen = await setup(page, false);
  await page.goto(`${WA_URL}/contacts`);
  await expect(
    page.getByText("No WhatsApp number is connected."),
  ).toBeVisible();
  expect(seen.calls.some((call) => call.startsWith("GET many/"))).toBe(true);
  expect(seen.calls.filter((call) => call.includes("/meta/whatsapp"))).toEqual(
    [],
  );
});

test("public opt-in: a Business Mind link posts to the native endpoint without cookies", async ({
  page,
}) => {
  const token = "wa1.0123456789abcdef0123456789abcdef.1999999999.c2lnbmF0dXJl";
  let body: unknown = null;
  let cookies = "unset";
  let manyCalls = 0;
  await page.route("**/api/v1/many/**", (route) => {
    manyCalls += 1;
    return route.fulfill(json({}, 404));
  });
  await page.route(`**/api/meta/whatsapp/opt-in/${token}`, async (route) => {
    body = route.request().postDataJSON();
    cookies = (await route.request().allHeaders())["cookie"] ?? "";
    return route.fulfill(
      json(
        {
          accepted: true,
          message: "Open WhatsApp and send the prepared message.",
          click_to_chat_url: "https://wa.me/15550100?text=START",
        },
        202,
      ),
    );
  });
  await page.goto(`/opt-in/${token}`);
  await page.getByLabel("WhatsApp number").fill("+1 555 000 1111");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(
    page.getByRole("link", { name: "Open WhatsApp and send" }),
  ).toHaveAttribute("href", "https://wa.me/15550100?text=START");
  expect(body).toEqual({ phone: "+15550001111" });
  expect(cookies).toBe("");
  expect(manyCalls).toBe(0);
});

test("public opt-in: an invalid native link says so", async ({ page }) => {
  const token = "wa1.0123456789abcdef0123456789abcdef.1.bad";
  await page.route(`**/api/meta/whatsapp/opt-in/${token}`, (route) =>
    route.fulfill(
      json({ error: { code: "NOT_FOUND", message: "Not valid." } }, 404),
    ),
  );
  await page.goto(`/opt-in/${token}`);
  await page.getByLabel("WhatsApp number").fill("+15550001111");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("not valid any more")).toBeVisible();
});
