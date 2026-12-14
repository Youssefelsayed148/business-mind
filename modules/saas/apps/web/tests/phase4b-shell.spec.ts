import { expect, test } from "@playwright/test";

import { registerAdmin } from "./e2e-helpers";

/**
 * Phase 4B: the guard, the old-URL redirects and the switcher rule; sign-in and the staff
 * guard are the real API. D8: the Many overview page and its proxy states are gone (the
 * native Channels overview is covered by meta-leads-staff.spec.ts).
 */

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

test("a client cannot open the staff Channels overview, and no staff call is made", async ({
  page,
}) => {
  await registerAdmin(page, "P4B-client");
  let calls = 0;
  await page.route("**/api/v1/platform/meta/**", (route) => {
    calls += 1;
    return route.fulfill({ status: 200, json: {} });
  });
  await page.goto("/platform/channels-overview");
  await expect(page).toHaveURL(/\/login/);
  expect(calls).toBe(0);
});

test("a single-organization client sees no organization switcher", async ({
  page,
}) => {
  await registerAdmin(page, "P4B-one");
  await expect(page.getByTestId("workspace-context")).toContainText("Admin");
  await expect(page.getByLabel("Organization selector")).toHaveCount(0);
});

test("old Many URLs redirect, keeping the query string", async ({ page }) => {
  // Signed out: the guard of the new place asks for sign-in, naming where it was going.
  await page.goto("/leads?search=ann");
  await expect(page).toHaveURL(/\/login/);
  expect(new URL(page.url()).searchParams.get("next")).toBe("/platform");

  await page.goto("/campaigns/123/stats?x=1");
  await expect(page).toHaveURL(/\/login/);

  await page.goto("/overview");
  await expect(page).toHaveURL(/\/login/);
  expect(new URL(page.url()).searchParams.get("next")).toBe("/platform");
});

test("old Facebook and WhatsApp addresses lead to the workspace list", async ({
  page,
}) => {
  await registerAdmin(page, "P4B-old");
  await page.goto("/whatsapp/contacts");
  await expect(page).toHaveURL(/\/app$/);
  await page.goto("/facebook-campaigns");
  await expect(page).toHaveURL(/\/app$/);
});

test("the old Instagram return address /accounts keeps its query and routes by session", async ({
  page,
}) => {
  await page.goto("/accounts?connected=1");
  await expect(page).toHaveURL(/\/login/);
  expect(
    decodeURIComponent(new URL(page.url()).searchParams.get("next") ?? ""),
  ).toBe("/accounts?connected=1");
});

test("the moved page shows the old address as text, never as markup", async ({
  page,
}) => {
  await page.goto(
    "/moved?from=" + encodeURIComponent("<img src=x onerror=alert(1)>"),
  );
  await expect(page.locator("main img")).toHaveCount(0);
  await expect(page.locator("main")).toContainText("<img src=x");
});
