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
