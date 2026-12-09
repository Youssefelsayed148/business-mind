/**
 * D2c WhatsApp campaigns and health with a MOCKED API (tests/meta-fixtures.ts): a campaign to
 * three mock contacts is dry-run, started, sent in batches and its stats fill in; the list
 * shows it; create posts the form; health shows each number and saves outreach settings;
 * failures show a retry; the flag off keeps the Many view and makes no native call. It does
 * not prove the API routes (tests/test_meta_wa_campaigns_*.py do).
 */
import { expect, test, type Page, type Route } from "@playwright/test";

import { META_TENANT, mockMetaApi } from "./meta-fixtures";

const ROOT = `/app/${META_TENANT}/whatsapp`;
const BASE = `tenants/${META_TENANT}/meta/whatsapp`;
const CAMPAIGN_ID = "camp-1";

const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});

const CAMPAIGN = {
  id: CAMPAIGN_ID,
  account_id: "acc-wa-1",
  name: "Spring offer",
  status: "draft",
  template_name: "spring_offer",
  template_language: "en_US",
  template_category: "marketing",
  template_status: "approved",
  template_synced_at: "2026-12-09T10:00:00Z",
  variable_mapping: {
    "1": { source: "contact.display_name", fallback: "friend" },
  },
  throttle_per_minute: 30,
  scheduled_at: null,
  started_at: null,
  completed_at: null,
  paused_reason: null,
  total_recipients: 0,
  sent_count: 0,
  delivered_count: 0,
  read_count: 0,
  failed_count: 0,
  skipped_count: 0,
  created_at: "2026-12-09T10:00:00Z",
  updated_at: "2026-12-09T10:00:00Z",
};

/** The stats answers, in order: draft, first batch (2 of 3 sent), then all done. */
const STATS = [
  { campaign: CAMPAIGN, recipient_statuses: {}, reasons: {}, row_count: 0 },
  {
    campaign: {
      ...CAMPAIGN,
      status: "running",
      started_at: "2026-12-09T10:01:00Z",
      total_recipients: 3,
      sent_count: 2,
    },
    recipient_statuses: { sent: 2, pending: 1 },
    reasons: {},
    row_count: 3,
  },
  {
    campaign: {
      ...CAMPAIGN,
      status: "completed",
      started_at: "2026-12-09T10:01:00Z",
      completed_at: "2026-12-09T10:03:00Z",
      total_recipients: 3,
      sent_count: 3,
      delivered_count: 2,
      read_count: 1,
    },
    recipient_statuses: { sent: 1, delivered: 1, read: 1 },
    reasons: {},
    row_count: 3,
  },
];

const HEALTH = {
  account_id: "acc-wa-1",
  display_name: "Acme support line",
  phone_number_id: "109876543210",
  account_status: "connected",
  blocked_reason: null,
  quality_rating: "GREEN",
  messaging_limit_tier: "TIER_1K",
  outreach_paused: false,
  outreach_paused_reason: null,
  outreach_paused_at: null,
  health_checked_at: "2026-12-09T10:00:00Z",
  health_age_seconds: 120,
  sent_recipient_count_24h: 3,
  daily_cap: 250,
  ctwa_counts_as_consent: false,
  transactional_utility_attested: false,
};

async function setup(
  page: Page,
  {
    metaNative = true,
    campaigns = [CAMPAIGN] as unknown[],
    health = [HEALTH] as unknown[],
    failStats = false,
    calls = [] as string[],
    bodies = {} as Record<string, unknown>,
  } = {},
) {
  let started = false;
  let statsAfterStart = 0;
  let failedOnce = false;
  let healthNow = health;
  await mockMetaApi(page, {
    metaNative,
    calls,
    extra: async (route: Route, path: string) => {
      const method = route.request().method();
      const key = `${method} ${path}`;
      if (method !== "GET") bodies[key] = route.request().postDataJSON();
      if (path.startsWith(`many/orgs/${META_TENANT}/whatsapp/accounts`)) {
        await route.fulfill(json([]));
        return true;
      }
      if (key === `GET ${BASE}/campaigns`) {
        await route.fulfill(json({ items: campaigns }));
        return true;
      }
      if (key === `POST ${BASE}/campaigns`) {
        await route.fulfill(json({ ...CAMPAIGN, id: "camp-new" }, 201));
        return true;
      }
      if (method === "GET" && /\/campaigns\/[^/]+\/stats$/.test(path)) {
        if (failStats && !failedOnce) {
          failedOnce = true;
          await route.fulfill(
            json({ error: { code: "UNAVAILABLE", message: "down" } }, 503),
          );
          return true;
        }
        // Draft until started; then the first batch, then everything sent.
        const index = started ? Math.min(1 + statsAfterStart, 2) : 0;
        if (started) statsAfterStart += 1;
        await route.fulfill(json(STATS[index]));
        return true;
      }
      if (key === `POST ${BASE}/campaigns/${CAMPAIGN_ID}/dry-run`) {
        await route.fulfill(
          json({
            eligible: 3,
            terminal_skips: { count: 1, reasons: { contact_opted_out: 1 } },
            deferrable_blocks: { count: 0, reasons: {} },
            estimated_days_to_finish: 1,
            daily_cap: 250,
            used_in_rolling_24h: 0,
          }),
        );
        return true;
      }
      if (key === `POST ${BASE}/campaigns/${CAMPAIGN_ID}/start`) {
        started = true;
        await route.fulfill(json({ ...CAMPAIGN, dispatch_queued: true }, 202));
        return true;
      }
      if (key === `GET ${BASE}/health`) {
        await route.fulfill(json({ items: healthNow }));
        return true;
      }
      if (key === `POST ${BASE}/health/${HEALTH.account_id}/refresh`) {
        await route.fulfill(
          json({ accepted: true, account_id: HEALTH.account_id }, 202),
        );
        return true;
      }
      if (key === `PATCH ${BASE}/outreach-settings/${HEALTH.account_id}`) {
        const body = route.request().postDataJSON() as Record<string, unknown>;
        const saved = {
          ...HEALTH,
          daily_cap: body.outreach_daily_cap,
          ctwa_counts_as_consent: body.ctwa_counts_as_consent,
        };
        healthNow = [saved];
        await route.fulfill(json(saved));
        return true;
      }
      return false;
    },
  });
}

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

test("a campaign to 3 mock contacts: dry run, start, batches, stats fill in", async ({
  page,
}) => {
  const calls: string[] = [];
  await setup(page, { calls });
  await page.goto(`${ROOT}/campaigns/${CAMPAIGN_ID}`);
  const detail = page.getByTestId("wa-native-campaign-detail");
  await expect(
    detail.getByRole("heading", { name: "Spring offer" }),
  ).toBeVisible();
  await expect(page.getByTestId("wa-native-campaign-status")).toHaveText(
    "Draft",
  );
  await expect(page.getByTestId("wa-native-template-status")).toHaveText(
    "Approved",
  );

  await page.getByTestId("wa-native-dry-run").click();
  const dry = page.getByTestId("wa-native-dry-run-result");
  await expect(dry).toContainText("Would receive it now");
  await expect(dry).toContainText("3");
  await expect(page.getByTestId("wa-native-dry-skips")).toContainText(
    "Opted out",
  );

  await page.getByTestId("wa-native-start").click();
  // First batch: 2 of 3 sent, one still waiting.
  await expect(page.getByTestId("wa-native-campaign-status")).toHaveText(
    "Running",
  );
  await expect(page.getByTestId("wa-native-metric-recipients")).toContainText(
    "3",
  );
  await expect(page.getByTestId("wa-native-metric-sent")).toContainText("2");
  await expect(page.getByTestId("wa-native-statuses")).toContainText("Waiting");
  await expect(page.getByTestId("wa-native-pause")).toBeVisible();

  // The live refresh brings the last batch and the delivery receipts.
  await expect(page.getByTestId("wa-native-campaign-status")).toHaveText(
    "Completed",
    { timeout: 12000 },
  );
  await expect(page.getByTestId("wa-native-metric-sent")).toContainText("3");
  await expect(page.getByTestId("wa-native-metric-delivered")).toContainText(
    "2",
  );
  await expect(page.getByTestId("wa-native-metric-read")).toContainText("1");
  await expect(page.getByTestId("wa-native-controls")).toHaveCount(0);

  expect(calls).toContain(`POST ${BASE}/campaigns/${CAMPAIGN_ID}/dry-run`);
  expect(calls).toContain(`POST ${BASE}/campaigns/${CAMPAIGN_ID}/start`);
  expect(calls.filter((call) => call.includes("/many/"))).toEqual([]);
});

test("the list shows the campaign, its number and progress", async ({
  page,
}) => {
  await setup(page, { campaigns: [STATS[2].campaign] });
  await page.goto(`${ROOT}/campaigns`);
  const table = page.getByTestId("wa-native-campaigns-table");
  await expect(table).toContainText("Spring offer");
  await expect(table).toContainText("Acme support line");
  await expect(table).toContainText("spring_offer (en_US)");
  await expect(table).toContainText("3 of 3 sent");
  await expect(page.getByTestId("wa-native-campaign-status")).toHaveText(
    "Completed",
  );
  await page.getByTestId(`wa-native-campaign-${CAMPAIGN_ID}`).click();
  await expect(page).toHaveURL(new RegExp(`/campaigns/${CAMPAIGN_ID}$`));
});

test("empty list offers a new campaign; no number links to Channels", async ({
  page,
}) => {
  await setup(page, { campaigns: [] });
  await page.goto(`${ROOT}/campaigns`);
  await expect(page.getByTestId("meta-state-empty")).toContainText(
    "No campaigns yet",
  );
  await expect(
    page.getByTestId("wa-native-campaign-new").first(),
  ).toBeVisible();

  await setup(page, { campaigns: [], health: [] });
  await page.goto(`${ROOT}/campaigns`);
  await expect(page.getByTestId("meta-state-empty")).toContainText(
    "No WhatsApp number is connected",
  );
});

test("create posts the form and opens the new campaign", async ({ page }) => {
  const bodies: Record<string, unknown> = {};
  await setup(page, { bodies });
  await page.goto(`${ROOT}/campaigns/new`);
  const submit = page.getByTestId("wa-native-form-submit");
  await expect(submit).toBeDisabled();
  await page.getByTestId("wa-native-form-name").fill("Spring offer");
  await page.getByTestId("wa-native-form-template").fill("spring_offer");
  await page.getByTestId("wa-native-var-add").click();
  await page.getByTestId("wa-native-var-text-1").fill("friend");
  await submit.click();
  await expect(page).toHaveURL(/\/campaigns\/camp-new$/);
  expect(bodies[`POST ${BASE}/campaigns`]).toEqual({
    account_id: "acc-wa-1",
    name: "Spring offer",
    template_name: "spring_offer",
    template_language: "en_US",
    throttle_per_minute: 30,
    scheduled_at: null,
    variable_mapping: {
      "1": { source: "contact.display_name", fallback: "friend" },
    },
  });
});

test("a failed load shows a retry that recovers", async ({ page }) => {
  await setup(page, { failStats: true });
  await page.goto(`${ROOT}/campaigns/${CAMPAIGN_ID}`);
  await expect(page.getByTestId("meta-state-unavailable")).toBeVisible();
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByTestId("wa-native-campaign-status")).toHaveText(
    "Draft",
  );
});

test("health shows the number, refreshes and saves outreach settings", async ({
  page,
}) => {
  const calls: string[] = [];
  const bodies: Record<string, unknown> = {};
  await setup(page, { calls, bodies });
  await page.goto(`${ROOT}/health`);
  const card = page.getByTestId(`wa-native-health-${HEALTH.account_id}`);
  await expect(card).toContainText("Acme support line");
  await expect(page.getByTestId("wa-native-health-state")).toHaveText(
    "Ready for campaigns",
  );
  await expect(page.getByTestId("wa-native-health-quality")).toContainText(
    "GREEN",
  );
  await expect(page.getByTestId("wa-native-health-cap")).toContainText(
    "3 / 250",
  );

  await page.getByTestId("wa-native-cap").fill("40");
  await page.getByTestId("wa-native-ctwa").click();
  await page.getByTestId("wa-native-settings-save").click();
  await expect(page.getByText("Outreach settings saved.")).toBeVisible();
  await expect(page.getByTestId("wa-native-health-cap")).toContainText(
    "3 / 40",
  );
  expect(
    bodies[`PATCH ${BASE}/outreach-settings/${HEALTH.account_id}`],
  ).toEqual({
    ctwa_counts_as_consent: true,
    transactional_utility_attested: false,
    outreach_daily_cap: 40,
  });

  await page.getByTestId("wa-native-health-refresh").click();
  await expect(page.getByText("Health check requested.")).toBeVisible();
  expect(calls).toContain(`POST ${BASE}/health/${HEALTH.account_id}/refresh`);
  expect(calls.filter((call) => call.includes("/many/"))).toEqual([]);
});

test("flag off keeps the Many view and makes no native campaign call", async ({
  page,
}) => {
  const calls: string[] = [];
  await setup(page, { metaNative: false, calls });
  await page.goto(`${ROOT}/campaigns`);
  await expect(page.getByTestId("whatsapp-shell")).toBeVisible();
  await expect(page.getByText("No WhatsApp number is connected")).toBeVisible();
  await expect(page.getByTestId("wa-native-campaigns")).toHaveCount(0);
  expect(calls.filter((call) => call.includes("/meta/whatsapp/"))).toEqual([]);
  expect(calls.some((call) => call.startsWith("GET many/orgs/"))).toBe(true);
});
