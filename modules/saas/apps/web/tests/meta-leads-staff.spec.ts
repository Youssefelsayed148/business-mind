/**
 * D4b with a MOCKED API: the Overview channel activity card, the contacts source filter and
 * export link, and the /platform staff pages on native data (Channels overview, leads with a
 * per-organization CSV, messages with retry, logs). With the flag off the card stays hidden
 * and the staff pages keep the Many proxy. It does not prove the API routes
 * (tests/test_meta_leads_overview.py and tests/test_meta_platform_staff.py do).
 */
import { expect, test, type Page, type Route } from "@playwright/test";

const TENANT = "11111111-1111-4111-8111-111111111111";
const BOT = "22222222-2222-4222-8222-222222222222";
const T = `tenants/${TENANT}`;

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });

const OVERVIEW = {
  window_days: 7,
  since: "2026-12-02T00:00:00Z",
  totals: {
    messages_in: 41,
    messages_out: 37,
    failed_sends: 2,
    active_conversations: 6,
    new_leads: 5,
  },
  channels: [
    { channel: "whatsapp", messages_in: 30, messages_out: 29, failed_sends: 2 },
    { channel: "messenger", messages_in: 11, messages_out: 8, failed_sends: 0 },
    { channel: "instagram", messages_in: 0, messages_out: 0, failed_sends: 0 },
  ],
  accounts: {
    connected: 2,
    needs_reauth: 1,
    by_platform: { whatsapp: 1, facebook: 2, instagram: 0 },
  },
};

const ORG = { id: TENANT, name: "Acme" };

const FAILED = {
  id: "33333333-3333-4333-8333-333333333333",
  organization: ORG,
  conversation_id: "conv-1",
  channel: "whatsapp",
  account_name: "Acme support line",
  sender_type: "ai",
  delivery_status: "failed",
  error_code: "meta_131047",
  provider_message_id: null,
  connection_status: "active",
  retryable: true,
  created_at: "2026-12-09T10:00:00Z",
  accepted_at: null,
};

interface Mock {
  metaNative?: boolean;
  staff?: boolean;
  calls: string[];
  bodies: Record<string, unknown>;
}

async function mock(page: Page, options: Mock) {
  let retried = false;
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.replace("/api/v1/", "");
    const call = `${request.method()} ${path}${url.search}`;
    options.calls.push(call);
    if (request.method() === "POST")
      options.bodies[path] = request.postDataJSON();
    if (path === "auth/config")
      return json(route, {
        self_serve_signup: false,
        meta_native: options.metaNative ?? true,
      });
    if (path === "auth/me")
      return json(route, {
        id: "d4b-user",
        email: "d4b@example.com",
        is_platform_staff: !!options.staff,
        memberships: options.staff
          ? []
          : [
              {
                tenant_id: TENANT,
                tenant_name: "Acme",
                tenant_slug: "acme",
                role: "admin",
                status: "active",
              },
            ],
      });
    if (path.startsWith("platform/tenants"))
      return json(route, {
        tenants: [
          {
            id: TENANT,
            name: "Acme",
            slug: "acme",
            status: "active",
            plan_label: "business",
          },
        ],
        total: 1,
      });
    if (path === `${T}/summary`) return json(route, { role: "admin" });
    // The setup guide is off here (404 hides its card).
    if (path.startsWith(`onboarding/`))
      return json(route, { error: { code: "NOT_FOUND", message: "off" } }, 404);
    if (path === `${T}/meta/overview`) return json(route, OVERVIEW);
    if (path === `${T}/bots`)
      return json(route, [
        {
          id: BOT,
          name: "Bot",
          status: "active",
          config: {},
          widget_locator: null,
        },
      ]);
    if (path === `${T}/inbox/counts`)
      return json(route, {
        waiting_human: 0,
        assigned_to_me: 0,
        unread_messages: 0,
        unread_conversations: 0,
      });
    if (path === `${T}/inbox`)
      return json(route, { conversations: [], total: 0, limit: 5, offset: 0 });
    if (path === `${T}/quota`)
      return json(route, {
        placeholder: true,
        plan: "business",
        warnings: [],
        at_limit: [],
        usage: {},
        limits: {},
        measured_tokens_this_month: 0,
      });
    if (path === `${T}/contacts`) {
      const source = url.searchParams.get("source");
      const lead = {
        id: "contact-lead",
        display_name: "Wa Lead",
        email: null,
        phone: "+15550000001",
        stage: "lead",
        tags: [],
        custom_fields: {},
        consent: {},
        source_channel: "whatsapp",
        channels: ["whatsapp"],
        created_at: "2026-12-09T10:00:00Z",
        updated_at: "2026-12-09T10:00:00Z",
      };
      const typed = {
        ...lead,
        id: "contact-typed",
        display_name: "Typed In",
        phone: null,
        source_channel: null,
        channels: [],
      };
      return json(route, {
        contacts: source === "channel_lead" ? [lead] : [lead, typed],
      });
    }
    if (path === "platform/meta/overview")
      return json(route, {
        window_days: 1,
        since: "2026-12-09T00:00:00Z",
        totals: {
          organizations: 1,
          native_connections: 2,
          accounts_connected: 3,
          accounts_needs_reauth: 1,
          messages_in: 12,
          messages_out: 10,
          failed_sends: 1,
          active_conversations: 4,
          new_leads: 2,
          webhook_failures: 7,
        },
        channels: OVERVIEW.channels,
        organizations: [
          {
            organization: ORG,
            accounts: 3,
            messages_in: 12,
            messages_out: 10,
            failed_sends: 1,
            new_leads: 2,
          },
        ],
      });
    if (path === "platform/meta/leads")
      return json(route, {
        total: 1,
        leads: [
          {
            contact_id: "contact-lead",
            organization: ORG,
            display_name: "Wa Lead",
            email: null,
            phone: "+15550000001",
            source_channel: "whatsapp",
            identities: [
              {
                channel: "whatsapp",
                external_id: "15550000001",
                account_name: "Acme support line",
                first_seen: "2026-12-09T10:00:00Z",
              },
            ],
            created_at: "2026-12-09T10:00:00Z",
            updated_at: "2026-12-09T10:00:00Z",
          },
        ],
      });
    if (path === "platform/meta/messages")
      return json(route, {
        total: retried ? 0 : 1,
        messages: retried ? [] : [FAILED],
      });
    if (path === `platform/meta/messages/${FAILED.id}/retry`) {
      retried = true;
      return json(route, {
        message: { ...FAILED, delivery_status: "pending", retryable: false },
      });
    }
    if (path === "platform/meta/logs")
      return json(route, {
        logs: [
          {
            id: "log-1",
            source: "webhook",
            level: "error",
            event_type: "webhook.message.failed",
            message: "Webhook delivery failed",
            organization: ORG,
            actor_email: null,
            target_type: "meta_webhook_delivery",
            target_id: "d-1",
            metadata: { error: "routing_error" },
            created_at: "2026-12-09T10:00:00Z",
          },
        ],
      });
    if (path.startsWith("many/"))
      return json(
        route,
        path.endsWith("stats/overview")
          ? {
              active_campaigns: 3,
              triggers_today: 12,
              messages_sent_today: 9,
              failed_messages_today: 1,
              new_leads_today: 4,
            }
          : [],
      );
    return json(route, {});
  });
}

function state(overrides: Partial<Mock> = {}): Mock {
  return { calls: [], bodies: {}, ...overrides };
}

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

test("the Overview shows the channel activity card from native data", async ({
  page,
}) => {
  const mocked = state();
  await mock(page, mocked);
  await page.goto(`/app/${TENANT}`);
  const card = page.getByTestId("meta-activity-card");
  await expect(card).toContainText("Messages received");
  await expect(card).toContainText("41");
  await expect(card).toContainText("1 need to reconnect");
  await expect(page.getByTestId("meta-activity-channels")).toContainText(
    "Messenger",
  );
  expect(mocked.calls).toContain(`GET ${T}/meta/overview?days=7`);
});

test("with the flag off the card is hidden and never asked for", async ({
  page,
}) => {
  const mocked = state({ metaNative: false });
  await mock(page, mocked);
  await page.goto(`/app/${TENANT}`);
  await expect(page.getByText("Waiting for a reply")).toBeVisible();
  await expect(page.getByTestId("meta-activity-card")).toHaveCount(0);
  expect(mocked.calls.some((call) => call.includes("meta/overview"))).toBe(
    false,
  );
});

test("contacts filter by source and the export keeps the filters", async ({
  page,
}) => {
  const mocked = state();
  await mock(page, mocked);
  await page.goto(`/app/${TENANT}/contacts`);
  await expect(page.getByText("Typed In")).toBeVisible();
  await page.getByTestId("contacts-source-filter").selectOption("channel_lead");
  await expect(page.getByText("Typed In")).toHaveCount(0);
  await expect(page.getByText("Wa Lead")).toBeVisible();
  expect(mocked.calls).toContain(`GET ${T}/contacts?source=channel_lead`);
  await expect(page.locator("a.contacts-export")).toHaveAttribute(
    "href",
    `/api/v1/${T}/contacts/export.csv?source=channel_lead`,
  );
});

test("staff see the native Channels overview and no Many call", async ({
  page,
}) => {
  const mocked = state({ staff: true });
  await mock(page, mocked);
  await page.goto("/platform/many");
  await expect(
    page.getByRole("heading", { name: "Channels overview" }),
  ).toBeVisible();
  const tiles = page.getByTestId("channels-overview");
  await expect(tiles).toContainText("Webhook failures today");
  await expect(tiles).toContainText("7");
  await expect(page.getByTestId("channels-overview-orgs")).toContainText(
    "Acme",
  );
  expect(mocked.calls.some((call) => call.includes(" many/"))).toBe(false);
});

test("with the flag off the staff overview keeps the Many proxy", async ({
  page,
}) => {
  const mocked = state({ staff: true, metaNative: false });
  await mock(page, mocked);
  await page.goto("/platform/many");
  await expect(page.getByTestId("many-overview")).toContainText(
    "Active campaigns",
  );
  expect(mocked.calls).toContain("GET many/staff/stats/overview");
  expect(mocked.calls.some((call) => call.includes("platform/meta"))).toBe(
    false,
  );
});

test("staff filter native leads and export one organization", async ({
  page,
}) => {
  const mocked = state({ staff: true });
  await mock(page, mocked);
  await page.goto("/platform/leads");
  const table = page.getByTestId("native-staff-leads");
  await expect(table).toContainText("Wa Lead");
  await expect(table).toContainText("15550000001");
  await page.getByTestId("native-leads-channel").selectOption("whatsapp");
  await expect
    .poll(() => mocked.calls)
    .toContain("GET platform/meta/leads?channel=whatsapp&limit=100");
  await expect(page.getByTestId("leads-export")).toBeDisabled();
  await page.getByTestId("leads-export-org").selectOption(TENANT);
  await expect(page.getByTestId("leads-export")).toHaveAttribute(
    "href",
    `/api/v1/platform/meta/leads/export.csv?tenant_id=${TENANT}&channel=whatsapp`,
  );
});

test("staff retry a failed native message for its organization", async ({
  page,
}) => {
  const mocked = state({ staff: true });
  await mock(page, mocked);
  await page.goto("/platform/messages");
  const table = page.getByTestId("native-staff-messages");
  await expect(table).toContainText("meta_131047");
  await expect(table).not.toContainText("private");
  await page.getByTestId(`native-retry-${FAILED.id}`).click();
  await expect(
    page.getByText("The message was queued to send again."),
  ).toBeVisible();
  expect(mocked.bodies[`platform/meta/messages/${FAILED.id}/retry`]).toEqual({
    tenant_id: TENANT,
  });
  await expect(
    page.getByText("No messages match these filters."),
  ).toBeVisible();
});

test("staff read native logs with a level filter", async ({ page }) => {
  const mocked = state({ staff: true });
  await mock(page, mocked);
  await page.goto("/platform/logs");
  const table = page.getByTestId("native-staff-logs");
  await expect(table).toContainText("webhook.message.failed");
  await expect(table).toContainText("Acme");
  await page.getByTestId("native-logs-level").selectOption("error");
  await expect
    .poll(() => mocked.calls)
    .toContain("GET platform/meta/logs?level=error&limit=200");
});
