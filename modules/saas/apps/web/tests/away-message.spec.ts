/**
 * The away message screens with a MOCKED API (tests/meta-fixtures.ts): the card on the
 * Automations page, the choice on New automation, saving, switching on and off, and a
 * viewer who only reads. It does not prove the API (tests/test_away_message.py).
 */
import { expect, test, type Page } from "@playwright/test";

import { META_TENANT, mockMetaApi, type MetaOrgRole } from "./meta-fixtures";

const PATH = `tenants/${META_TENANT}/away-message`;

async function setup(
  page: Page,
  options: {
    role?: MetaOrgRole;
    configured?: boolean;
    metaNative?: boolean;
  } = {},
) {
  const saved: Record<string, unknown>[] = [];
  let rule: Record<string, unknown> = {
    configured: false,
    enabled: false,
    timezone: "Africa/Cairo",
    days: [6, 0, 1, 2, 3],
    start_time: "09:00",
    end_time: "17:00",
    message_en: "",
    message_ar: "",
    channels: ["whatsapp", "messenger"],
    bot_outside_hours: "answer",
    sent_count: 0,
    connected_channels: ["whatsapp"],
    ...(options.configured
      ? { configured: true, enabled: true, message_en: "We are closed." }
      : {}),
  };
  await mockMetaApi(page, {
    role: options.role,
    metaNative: options.metaNative,
    extra: async (route, path) => {
      const answer = (body: unknown) =>
        route.fulfill({
          contentType: "application/json",
          body: JSON.stringify(body),
        });
      if (path === PATH) {
        if (route.request().method() === "PUT") {
          const body = route.request().postDataJSON();
          saved.push(body);
          rule = { ...rule, ...body, configured: true };
        }
        await answer(rule);
        return true;
      }
      if (path.startsWith(`tenants/${META_TENANT}/meta/automations`)) {
        await answer([]);
        return true;
      }
      return false;
    },
  });
  return saved;
}

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("away message is a choice on New automation and can be saved", async ({
  page,
}) => {
  const saved = await setup(page);
  await page.goto(`/app/${META_TENANT}/automations/new`);
  await page.getByRole("radio", { name: /Away message/ }).check();
  const form = page.getByTestId("away-form");
  const save = form.getByRole("button", { name: "Save away message" });
  await expect(save).toBeDisabled();
  await expect(page.getByTestId("away-missing")).toContainText(
    "Write the message",
  );
  await form.getByRole("textbox", { name: "English" }).fill("We are closed.");
  await form.getByRole("textbox", { name: "Arabic" }).fill("نحن مغلقون الآن");
  await form.getByRole("button", { name: "Sat" }).click();
  await form.getByRole("radio", { name: /Bot stays quiet/ }).check();
  await save.click();
  await expect(page.getByText("Away message saved.")).toBeVisible();
  expect(saved).toEqual([
    {
      enabled: true,
      timezone: "Africa/Cairo",
      days: [6, 0, 1, 2, 3, 5],
      start_time: "09:00",
      end_time: "17:00",
      message_en: "We are closed.",
      message_ar: "نحن مغلقون الآن",
      channels: ["whatsapp", "messenger"],
      bot_outside_hours: "quiet",
    },
  ]);
});

test("the Automations page shows the away message and switches it off", async ({
  page,
}) => {
  const saved = await setup(page, { configured: true });
  await page.goto(`/app/${META_TENANT}/automations`);
  const card = page.getByTestId("away-card");
  await expect(card).toContainText("09:00 to 17:00");
  await expect(card.getByRole("link", { name: "Edit" })).toHaveAttribute(
    "href",
    `/app/${META_TENANT}/automations/away`,
  );
  const toggle = card.getByRole("switch", { name: "Run the away message" });
  await toggle.click();
  await expect(toggle).not.toBeChecked();
  expect(saved.map((body) => body.enabled)).toEqual([false]);
});

test("a viewer reads the away message but cannot change it", async ({
  page,
}) => {
  await setup(page, { configured: true, role: "viewer" });
  await page.goto(`/app/${META_TENANT}/automations/away`);
  const form = page.getByTestId("away-form");
  await expect(form.getByRole("textbox", { name: "English" })).toBeDisabled();
  await expect(
    form.getByRole("button", { name: "Save away message" }),
  ).toHaveCount(0);
});
