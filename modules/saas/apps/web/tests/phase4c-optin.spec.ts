import { expect, test } from "@playwright/test";

/**
 * The public WhatsApp opt-in page posts to Business Mind's native route (D2b). D8: older Many
 * links are no longer forwarded to Many; every token goes to the native route, which answers
 * a token it did not issue as not valid any more (404).
 */
const TOKEN = "wa1.0123456789abcdef0123456789abcdef.1999999999.c2lnbmF0dXJl";
const OLD_MANY_TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJhIjoxfQ.c2lnbmF0dXJl";
const CALL = `**/api/meta/whatsapp/opt-in/${TOKEN}`;

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

test("a visitor opts in without a login and gets the WhatsApp link", async ({
  page,
}) => {
  let body: unknown = null;
  let sentCookies = "unset";
  await page.route(CALL, async (route) => {
    body = route.request().postDataJSON();
    sentCookies = (await route.request().allHeaders())["cookie"] ?? "";
    return route.fulfill({
      status: 202,
      json: {
        accepted: true,
        message: "Open WhatsApp.",
        click_to_chat_url: "https://wa.me/201001234567?text=JOIN",
      },
    });
  });
  await page.goto(`/opt-in/${TOKEN}`);
  await expect(
    page.getByRole("heading", { name: "Confirm WhatsApp messages" }),
  ).toBeVisible();
  await page.getByLabel("WhatsApp number").fill("+20 100 123-4567");
  await page.getByRole("button", { name: "Continue" }).click();
  const link = page.getByRole("link", { name: "Open WhatsApp and send" });
  await expect(link).toHaveAttribute(
    "href",
    "https://wa.me/201001234567?text=JOIN",
  );
  expect(body).toEqual({ phone: "+201001234567" });
  expect(sentCookies).toBe("");
});

test("a number without + is refused in the page, before any call", async ({
  page,
}) => {
  let calls = 0;
  await page.route(CALL, (route) => {
    calls += 1;
    return route.fulfill({ status: 202, json: {} });
  });
  await page.goto(`/opt-in/${TOKEN}`);
  await page.getByLabel("WhatsApp number").fill("01001234567");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("starting with +")).toBeVisible();
  expect(calls).toBe(0);
});

for (const [status, text] of [
  [404, "not valid any more"],
  [429, "Too many requests"],
  [502, "not available"],
] as const) {
  test(`a ${status} answer is shown in plain words`, async ({ page }) => {
    await page.route(CALL, (route) =>
      route.fulfill({
        status,
        json: {
          error: {
            code: status === 502 ? "UNAVAILABLE" : "X",
            message: "The channel service is not available right now.",
          },
        },
      }),
    );
    await page.goto(`/opt-in/${TOKEN}`);
    await page.getByLabel("WhatsApp number").fill("+201001234567");
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page.locator(".field-error")).toContainText(text);
    await expect(page.locator(".field-error")).not.toContainText(String(status));
  });
}

test("a link that is not wa.me is never opened", async ({ page }) => {
  await page.route(CALL, (route) =>
    route.fulfill({
      status: 202,
      json: { accepted: true, click_to_chat_url: "https://evil.example/x" },
    }),
  );
  await page.goto(`/opt-in/${TOKEN}`);
  await page.getByLabel("WhatsApp number").fill("+201001234567");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByTestId("optin-done")).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Open WhatsApp and send" }),
  ).toHaveCount(0);
  await expect(
    page.getByText("could not be opened automatically"),
  ).toBeVisible();
});

test("an old Many link goes to the native route, never to Many", async ({
  page,
}) => {
  const seen: string[] = [];
  await page.route("**/api/**", (route) => {
    seen.push(new URL(route.request().url()).pathname);
    return route.fulfill({
      status: 404,
      json: { error: { code: "NOT_FOUND", message: "no" } },
    });
  });
  await page.goto(`/opt-in/${OLD_MANY_TOKEN}`);
  await page.getByLabel("WhatsApp number").fill("+201001234567");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.locator(".field-error")).toContainText("not valid any more");
  expect(seen).toContain(`/api/meta/whatsapp/opt-in/${OLD_MANY_TOKEN}`);
  expect(seen.filter((path) => path.startsWith("/api/v1/many"))).toEqual([]);
});
