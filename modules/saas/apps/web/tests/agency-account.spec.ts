/** "New organization" for agency accounts, with a MOCKED API. Rules: apps/api tests/test_agency_accounts.py. */
import { expect, type Page, test } from "@playwright/test";

const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});

async function mock(page: Page, extra: Record<string, number>) {
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname.replace(
      "/api/v1/",
      "",
    );
    if (path === "auth/config")
      return route.fulfill(json({ self_serve_signup: true }));
    if (path === "auth/me")
      return route.fulfill(
        json({
          id: "u1",
          email: "o@example.com",
          is_platform_staff: false,
          memberships: [
            {
              tenant_id: "11111111-1111-1111-1111-111111111111",
              tenant_name: "Acme",
              tenant_slug: "acme",
              role: "admin",
            },
          ],
          ...extra,
        }),
      );
    return route.fulfill(
      json({ error: { code: "NOT_FOUND", message: "no" } }, 404),
    );
  });
  await page.goto("/app");
}

const form = (page: Page) =>
  page.getByRole("region", { name: "Create organization" });

test("an agency account with room can add an organization", async ({
  page,
}) => {
  await mock(page, { organization_limit: 10, organizations_used: 1 });
  await expect(page.getByTestId("agency-usage")).toContainText("1 of 10");
  await expect(
    form(page).getByRole("heading", { name: "New organization" }),
  ).toBeVisible();
});

test("a full agency account and a normal account get no form", async ({
  page,
}) => {
  await mock(page, { organization_limit: 10, organizations_used: 10 });
  await expect(page.getByTestId("agency-usage")).toContainText("10 of 10");
  await expect(form(page)).toHaveCount(0);
  await page.unrouteAll();
  await mock(page, {});
  await expect(page.getByText("Acme").first()).toBeVisible();
  await expect(page.getByTestId("agency-usage")).toHaveCount(0);
  await expect(form(page)).toHaveCount(0);
});
