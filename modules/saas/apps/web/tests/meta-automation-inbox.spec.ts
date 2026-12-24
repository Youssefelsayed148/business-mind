/**
 * Automation messages in the inbox and the follow card on the "New automation" form, with a
 * MOCKED API. The stored rows are proven by the API tests (tests/test_meta_automation_inbox.py).
 */
import { expect, test } from "@playwright/test";

const TENANT = "00000000-0000-0000-0000-000000000001";
const CONVERSATION = "00000000-0000-0000-0000-000000000002";
const label = (kind: string) => ({
  campaign_id: "a1",
  name: "عرض الأسعار",
  platform: "instagram",
  kind,
});
const ROW = {
  id: CONVERSATION,
  bot_id: "bot",
  contact_id: null,
  contact_name: "mona.k",
  channel: "instagram",
  connection_status: "active",
  connection_name: "Acme",
  mode: "ai",
  status: "open",
  assigned_user_id: null,
  tags: [],
  handoff_reason: null,
  last_message_at: "2026-12-20T10:00:00Z",
};
const MESSAGES = [
  ["comment", "What is the price?"],
  ["follow_card", "Follow us first\nTap once you follow"],
  ["tap", "I'm following!"],
  ["message", "Here is the price list"],
];

for (const width of [360, 1280])
  test(`inbox labels automation messages at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.route("**/api/v1/**", async (route) => {
      const path = new URL(route.request().url()).pathname;
      let data: unknown = [];
      if (path.endsWith("/auth/me"))
        data = {
          id: "editor",
          email: "editor@example.test",
          is_platform_staff: false,
          memberships: [
            {
              tenant_id: TENANT,
              tenant_name: "Acme",
              tenant_slug: "acme",
              role: "editor",
            },
          ],
        };
      else if (path.endsWith(`/conversations/${CONVERSATION}`))
        data = {
          conversation: ROW,
          messages: MESSAGES.map(([kind, text], index) => ({
            id: String(index),
            sender_type: "automation",
            automation: label(kind),
            text,
            citations: [],
            can_answer: null,
            needs_human: false,
            created_at: `2026-12-20T10:0${index}:00Z`,
          })),
        };
      else if (path.endsWith("/inbox"))
        data = {
          conversations: [
            {
              ...ROW,
              automation: label("message"),
              last_message: "Here is the price list",
              unread_count: 0,
            },
          ],
          total: 1,
          limit: 50,
          offset: 0,
        };
      else if (path.endsWith("/counts"))
        data = {
          waiting_human: 0,
          assigned_to_me: 0,
          unread_messages: 0,
          unread_conversations: 0,
        };
      else if (path.endsWith("/events"))
        return route.fulfill({
          contentType: "text/event-stream",
          body: ": keep-alive\n\n",
        });
      await route.fulfill({ json: data });
    });
    await page.goto(`/app/${TENANT}/inbox`);
    await expect(page.getByTestId("inbox-row-automation")).toHaveText(
      "Instagram automation: عرض الأسعار",
    );
    await page.goto(`/app/${TENANT}/inbox/${CONVERSATION}`);
    const labels = page.getByTestId("message-automation");
    await expect(labels).toHaveCount(4);
    for (const [index, kind] of [
      "Comment on your post",
      "Follow card",
      "Tapped the button",
      "Private message",
    ].entries())
      await expect(labels.nth(index)).toHaveText(
        `Instagram automation: عرض الأسعار · ${kind}`,
      );
    await expect(page.locator('[data-from="customer"]')).toHaveCount(2);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    ).toBeTruthy();
    if (process.env.SHOT_DIR)
      await page.screenshot({ path: `${process.env.SHOT_DIR}/inbox-${width}.png` });
  });

test("new Instagram automation can ask for a follow first; Facebook cannot", async ({
  page,
}) => {
  let created: Record<string, unknown> | undefined;
  const { META_TENANT, mockMetaApi } = await import("./meta-fixtures");
  const account = (id: string, platform: string) => ({
    id,
    platform,
    display_name: `Acme ${platform}`,
    external_id: id,
    status: "connected",
    connection_id: `c-${id}`,
  });
  await mockMetaApi(page, {
    role: "admin",
    metaNative: true,
    extra: async (route, path) => {
      const method = route.request().method();
      const platform = path.match(/meta\/(facebook|instagram)\/accounts$/)?.[1];
      if (platform || path.endsWith("/meta/accounts")) {
        const items = ["facebook", "instagram"].map((p) => account(`acc-${p}`, p));
        await route.fulfill({
          json: {
            accounts: platform
              ? items.filter((i) => i.platform === platform)
              : items,
          },
        });
        return true;
      }
      if (path.endsWith("/meta/automations") && method === "POST") {
        created = route.request().postDataJSON();
        await route.fulfill({ status: 201, json: { id: "new-1" } });
        return true;
      }
      return false;
    },
  });
  await page.goto(`/app/${META_TENANT}/automations/new`);
  const form = page.getByTestId("automation-create");
  await form.getByText("Acme facebook").click();
  await expect(page.getByTestId("automation-follow-first")).toHaveCount(0);
  await form.getByText("Acme instagram").click();
  await page.getByTestId("automation-follow-first").check();
  await form.getByLabel("Private message").fill("Hi");
  await form.getByLabel("Name", { exact: false }).last().fill("Gate");
  await page.getByTestId("automation-follow-title").fill("Follow us");
  await page.getByTestId("automation-follow-description").fill("Then tap");
  await page
    .getByTestId("automation-follow-url")
    .fill("https://instagram.com/acme");
  if (process.env.SHOT_DIR)
    await page.screenshot({
      path: `${process.env.SHOT_DIR}/new-automation.png`,
      fullPage: true,
    });
  await page.getByRole("button", { name: "Create as draft" }).click();
  await expect.poll(() => created).toMatchObject({
    account_id: "acc-instagram",
    delivery_mode: "follow_prompt",
    follow_prompt_title: "Follow us",
    follow_prompt_description: "Then tap",
    follow_prompt_profile_url: "https://instagram.com/acme",
    follow_prompt_button_label: null,
    follow_prompt_profile_label: null,
  });
});
