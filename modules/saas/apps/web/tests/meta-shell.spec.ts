/**
 * D-web shell smoke with a MOCKED API (tests/meta-fixtures.ts): the native Meta
 * components show loading, empty, ready, forbidden and error states, health is icon plus
 * text, the flag off makes no Meta call, retry works from the keyboard, phone width fits.
 * It does not prove the API route (that is the backend lane's tests).
 */
import { expect, test } from "@playwright/test";

import { META_TENANT, mockMetaApi } from "./meta-fixtures";

const URL_NATIVE = `/app/${META_TENANT}/channels/native`;
const ACCOUNTS_CALL = `GET tenants/${META_TENANT}/meta/accounts`;

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

test("flag off: not available, and no Meta call is made", async ({ page }) => {
  const calls: string[] = [];
  await mockMetaApi(page, { metaNative: false, calls });
  await page.goto(URL_NATIVE);
  await expect(page.getByTestId("meta-state-not_available")).toBeVisible();
  expect(calls).not.toContain(ACCOUNTS_CALL);
});

test("flag on: accounts per channel with health as icon and text", async ({ page }) => {
  await mockMetaApi(page);
  await page.goto(URL_NATIVE);
  const wa = page.getByTestId("meta-account-acc-wa-1");
  await expect(wa).toContainText("Acme support line");
  await expect(wa).toContainText("109876543210");
  await expect(wa.getByTestId("meta-health")).toHaveText("Connected");
  await expect(wa.getByTestId("meta-health").locator("svg")).toHaveCount(1);
  const fb = page.getByTestId("meta-account-acc-fb-1");
  await expect(fb.getByTestId("meta-health")).toHaveText("Needs reconnecting");
  await expect(page.getByTestId("meta-section-whatsapp")).toContainText("Acme support line");
  await expect(page.getByTestId("meta-section-facebook")).toContainText("Acme Store Page");
  // Instagram has no account: the empty state with the admin's one action.
  const ig = page.getByTestId("meta-section-instagram");
  await expect(ig.getByTestId("meta-state-empty")).toContainText(
    "No Instagram account is connected yet.",
  );
  await expect(ig.getByRole("link", { name: "Open Channels" })).toBeVisible();
});

test("a viewer sees the empty state without the action", async ({ page }) => {
  await mockMetaApi(page, { role: "viewer", accounts: [[]] });
  await page.goto(URL_NATIVE);
  await expect(page.getByTestId("meta-state-empty")).toHaveCount(3);
  await expect(page.getByRole("link", { name: "Open Channels" })).toHaveCount(0);
});

test("403 shows the forbidden state", async ({ page }) => {
  await mockMetaApi(page, { accounts: [{ status: 403, code: "FORBIDDEN" }] });
  await page.goto(URL_NATIVE);
  await expect(page.getByTestId("meta-state-forbidden")).toContainText(
    "Your role cannot open this page.",
  );
});

test("503 shows the error state; retry by keyboard loads the accounts", async ({ page }) => {
  const calls: string[] = [];
  await mockMetaApi(page, {
    calls,
    accounts: [{ status: 503, code: "UNAVAILABLE" }, []],
  });
  await page.goto(URL_NATIVE);
  await expect(page.getByTestId("meta-state-unavailable")).toBeVisible();
  const retry = page.getByRole("button", { name: "Try again" });
  await retry.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("meta-state-empty")).toHaveCount(3);
  expect(calls.filter((call) => call === ACCOUNTS_CALL)).toHaveLength(2);
});

test("phone width: cards fit without sideways scrolling, also right-to-left", async ({ page }) => {
  await mockMetaApi(page);
  await page.setViewportSize({ width: 375, height: 760 });
  await page.goto(URL_NATIVE);
  await expect(page.getByTestId("meta-account-acc-wa-1")).toBeVisible();
  for (const dir of ["ltr", "rtl"]) {
    await page.evaluate((value) => document.documentElement.setAttribute("dir", value), dir);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, `horizontal overflow in ${dir}`).toBeLessThanOrEqual(0);
  }
  await page.screenshot({ path: "test-results-meta/meta-shell-phone.png", fullPage: true });
});
