/**
 * Phase B4 billing shells with a MOCKED API: with enforcement off (entitlements 404) no lock
 * state shows anywhere; with it on the banner, the "payment needed" screen, the locked badge,
 * the upgrade page and the Owner-only billing page appear. It does not prove the API gate
 * (tests/test_pb_*.py do).
 */
import { expect, test, type Page, type Route } from "@playwright/test";

const TENANT = "22222222-2222-4222-8222-222222222222";
const BASE = `/app/${TENANT}`;

type Role = "owner" | "admin" | "viewer";

const LABELS = {
  channels_meta: "Connect WhatsApp and Facebook",
  data_export: "Export organization data and contacts",
  followups: "Scheduled follow-ups",
};
const PLANS = {
  free: [],
  starter: ["channels_meta", "data_export"],
  pro: ["channels_meta", "data_export", "followups"],
  business: ["channels_meta", "data_export", "followups"],
};

function status(plan: keyof typeof PLANS, state: string) {
  const keys: string[] = PLANS[plan];
  return {
    enforced: true,
    placeholder: true,
    plan_label: plan,
    lifecycle_state: state,
    locked: state === "payment_required" || state === "suspended",
    entitlements: Object.fromEntries(
      Object.keys(LABELS).map((key) => [key, keys.includes(key)]),
    ),
    labels: LABELS,
    plans: PLANS,
  };
}

const json = (body: unknown, code = 200) => ({
  status: code,
  contentType: "application/json",
  body: JSON.stringify(body),
});

interface MockOptions {
  role?: Role;
  /** Answers for GET entitlements, one per call; the last repeats. null = 404 (off). */
  entitlements?: (ReturnType<typeof status> | null | { status: number })[];
  calls?: string[];
}

async function mockApi(page: Page, options: MockOptions = {}) {
  const role = options.role ?? "owner";
  const answers = options.entitlements ?? [null];
  let entitlementCalls = 0;
  await page.route("**/api/v1/**", async (route: Route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace("/api/v1/", "");
    options.calls?.push(`${request.method()} ${path}`);
    if (path === "auth/config")
      return route.fulfill(json({ self_serve_signup: false }));
    if (path === "auth/me")
      return route.fulfill(
        json({
          id: "pb-user",
          email: "pb@example.com",
          is_platform_staff: false,
          memberships: [
            {
              tenant_id: TENANT,
              tenant_name: "Acme",
              tenant_slug: "acme",
              role: role === "viewer" ? "viewer" : "admin",
              status: "active",
            },
          ],
        }),
      );
    if (path === `tenants/${TENANT}/summary`)
      return route.fulfill(json({ role }));
    if (path === `tenants/${TENANT}/entitlements`) {
      const answer = answers[Math.min(entitlementCalls, answers.length - 1)];
      entitlementCalls += 1;
      if (answer === null)
        return route.fulfill(json({ detail: "Not Found" }, 404));
      if ("enforced" in answer) return route.fulfill(json(answer));
      return route.fulfill(
        json(
          { error: { code: "ERROR", message: "mocked", request_id: "r" } },
          answer.status,
        ),
      );
    }
    if (path === `tenants/${TENANT}`)
      return route.fulfill(
        json({ id: TENANT, name: "Acme", slug: "acme", retention_days: null }),
      );
    if (path === `tenants/${TENANT}/data/audit`)
      return route.fulfill(json({ events: [] }));
    return route.fulfill(json({}));
  });
}

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

test("enforcement off: no lock state anywhere", async ({ page }) => {
  await mockApi(page);
  await page.goto(`${BASE}/settings/data`);
  await expect(
    page.getByRole("heading", { name: /Export tenant data/ }),
  ).toBeVisible();
  await expect(page.getByTestId("locked-badge-data_export")).toHaveCount(0);
  await expect(page.getByTestId("billing-banner")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Billing" })).toHaveCount(0);
  for (const sub of ["billing", "upgrade", "payment-needed"]) {
    await page.goto(`${BASE}/settings/${sub}`);
    await expect(page.getByTestId("billing-not-available")).toBeVisible();
    await expect(page.getByTestId("payment-needed")).toHaveCount(0);
  }
});

test("locked organization: banner, payment needed screen and Owner billing page", async ({
  page,
}) => {
  await mockApi(page, { entitlements: [status("free", "suspended")] });
  await page.goto(`${BASE}/settings/data`);
  const banner = page.getByTestId("billing-banner");
  await expect(banner).toContainText("Payment needed");
  await expect(page.getByTestId("locked-badge-data_export")).toBeVisible();
  // The Owner sees Billing in the sidebar.
  await expect(
    page.getByRole("link", { name: "Billing" }).first(),
  ).toBeVisible();
  await banner.getByRole("link", { name: "What to do" }).click();
  await expect(page).toHaveURL(`${BASE}/settings/payment-needed`);
  const screen = page.getByTestId("payment-needed");
  await expect(screen).toContainText("Open Billing to see what is needed.");
  await screen.getByRole("link", { name: "Open Billing" }).click();
  await expect(page).toHaveURL(`${BASE}/settings/billing`);
  await expect(page.getByTestId("billing-page")).toBeVisible();
  await expect(page.getByTestId("billing-plan")).toHaveText("Free");
  await expect(page.getByTestId("billing-state")).toHaveText("Suspended");
  await expect(page.getByTestId("payment-needed")).toBeVisible();
  await expect(
    page.getByText("Online payment is not set up yet."),
  ).toBeVisible();
});

test("an Admin who is not the Owner cannot open Billing", async ({ page }) => {
  await mockApi(page, {
    role: "admin",
    entitlements: [status("starter", "payment_required")],
  });
  await page.goto(`${BASE}/settings/billing`);
  await expect(page.getByTestId("billing-forbidden")).toContainText(
    "Only the organization's Owner can open Billing.",
  );
  await expect(page.getByRole("link", { name: "Billing" })).toHaveCount(0);
  await page.goto(`${BASE}/settings/payment-needed`);
  const screen = page.getByTestId("payment-needed");
  await expect(screen).toContainText("Ask your organization's Owner");
  await expect(screen.getByRole("link", { name: "Open Billing" })).toHaveCount(
    0,
  );
});

test("upgrade page shows each plan and marks the current one", async ({
  page,
}) => {
  await mockApi(page, { entitlements: [status("starter", "past_due")] });
  await page.goto(`${BASE}/settings/upgrade`);
  await expect(page.getByTestId("upgrade-page")).toBeVisible();
  await expect(page.getByTestId("billing-banner")).toContainText(
    "Payment overdue",
  );
  for (const plan of ["free", "starter", "pro", "business"])
    await expect(page.getByTestId(`plan-${plan}`)).toBeVisible();
  const starter = page.getByTestId("plan-starter");
  await expect(starter).toHaveAttribute("data-current", "true");
  await expect(starter).toContainText("Current");
  await expect(starter.locator('li[data-included="false"]')).toContainText(
    "Scheduled follow-ups",
  );
  // Past due is a grace period: the export is not locked.
  await page.goto(`${BASE}/settings/data`);
  await expect(
    page.getByRole("heading", { name: /Export tenant data/ }),
  ).toBeVisible();
  await expect(page.getByTestId("locked-badge-data_export")).toHaveCount(0);
});

test("error state retries from the keyboard; phone width fits", async ({
  page,
}) => {
  await mockApi(page, {
    entitlements: [
      { status: 500 },
      { status: 500 },
      status("business", "active"),
    ],
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${BASE}/settings/billing`);
  const retry = page.getByRole("button", { name: "Try again" });
  await expect(page.getByText("Could not load billing.")).toBeVisible();
  await retry.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("billing-page")).toBeVisible();
  await expect(page.getByTestId("billing-state")).toHaveText("Active");
  await expect(page.getByTestId("payment-needed")).toHaveCount(0);
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
});
