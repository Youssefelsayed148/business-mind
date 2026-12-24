import { expect, type Page, test } from "@playwright/test";

/** Buttons under an agent message (v2 agent). The API is mocked at the network edge. */

const LOCATOR = "options";
const CONFIG = {
  bot_name: "Shop",
  assistant_name: "Aida",
  business_name: "Acme",
  welcome_message: { en: "Hello", ar: "مرحبا" },
  opening_questions: [],
  colour: "#123456",
  position: "right",
  default_language: "en",
  dir: "ltr",
};
const YES = "agent:yes:11111111-1111-4111-8111-111111111111:1";

interface Sent {
  text: string;
  option_id?: string;
}

async function mock(page: Page, sent: Sent[], lang: "en" | "ar" = "en") {
  const config = {
    ...CONFIG,
    default_language: lang,
    dir: lang === "ar" ? "rtl" : "ltr",
  };
  await page.route(`**/api/public/v1/widgets/${LOCATOR}/config`, (route) =>
    route.fulfill({ json: { available: true, config } }),
  );
  await page.route(`**/api/public/v1/widgets/${LOCATOR}/sessions`, (route) =>
    route.fulfill({
      status: 201,
      json: {
        session_id: "11111111-1111-4111-8111-111111111111",
        token: "tok",
        expires_at: new Date(Date.now() + 3_600_000).toISOString(),
        config,
      },
    }),
  );
  await page.route("**/api/public/v1/sessions/*/messages", (route) =>
    route.fulfill({ json: [] }),
  );
  await page.route("**/api/public/v1/sessions/*/messages/stream", (route) => {
    const body = route.request().postDataJSON() as Sent;
    sent.push(body);
    const n = sent.length;
    const done = {
      kind: "answer",
      visitor_message: { id: `v${n}`, created_at: "2026-12-24T10:00:00Z" },
      ai_message: {
        id: `a${n}`,
        text: body.option_id ? "Your order is ready." : "Please check: 2 x Box",
        citations: [],
        needs_human: false,
        created_at: "2026-12-24T10:00:01Z",
        options: body.option_id
          ? []
          : [
              { id: YES, label: "Yes" },
              { id: YES.replace("yes", "change"), label: "Change it" },
              { id: YES.replace("yes", "no"), label: "No <b>x</b>" },
            ],
      },
    };
    return route.fulfill({
      contentType: "text/event-stream",
      body: `event: done\ndata: ${JSON.stringify(done)}\n\n`,
    });
  });
}

test("tapping a button sends its label and id, then the buttons go away", async ({
  page,
}) => {
  const sent: Sent[] = [];
  await mock(page, sent);
  await page.goto(`/widget/frame?locator=${LOCATOR}`);
  const input = page.getByTestId("widget-input");
  await input.fill("2 boxes");
  await input.press("Enter");
  const options = page.getByTestId("widget-options");
  await expect(options.getByRole("button")).toHaveText([
    "Yes",
    "Change it",
    "No <b>x</b>", // plain text, never HTML
  ]);
  await options.getByRole("button", { name: "Yes" }).click();
  await expect(page.getByText("Your order is ready.")).toBeVisible();
  await expect(options).toHaveCount(0);
  expect(sent).toHaveLength(2);
  expect(sent[0].option_id).toBeUndefined();
  expect(sent[1]).toMatchObject({ text: "Yes", option_id: YES });
  await expect(page.getByTestId("widget-visitor-msg").last()).toHaveText("Yes");
});

test("typing instead of tapping also removes the buttons", async ({ page }) => {
  const sent: Sent[] = [];
  await mock(page, sent);
  await page.goto(`/widget/frame?locator=${LOCATOR}`);
  const input = page.getByTestId("widget-input");
  await input.fill("2 boxes");
  await input.press("Enter");
  await expect(page.getByTestId("widget-options")).toHaveCount(1);
  await input.fill("make it 3");
  await input.press("Enter");
  await expect(page.getByTestId("widget-ai-msg")).toHaveCount(3);
  // Only the newest message has buttons.
  await expect(page.getByTestId("widget-options")).toHaveCount(1);
  expect(sent[1].option_id).toBeUndefined();
});

test("phone, Arabic: buttons fit 320px and are big enough to tap", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await mock(page, [], "ar");
  await page.goto(`/widget/frame?locator=${LOCATOR}`);
  const input = page.getByTestId("widget-input");
  await input.fill("اتنين");
  await input.press("Enter");
  const group = page.getByRole("group", { name: "اختر رداً" });
  const buttons = group.getByRole("button");
  await expect(buttons).toHaveCount(3);
  for (const box of await buttons.evaluateAll((all) =>
    all.map((item) => item.getBoundingClientRect().toJSON()),
  )) {
    expect(box.height).toBeGreaterThanOrEqual(40);
    expect(box.left).toBeGreaterThanOrEqual(0);
    expect(box.right).toBeLessThanOrEqual(320);
  }
  // Right to left: the first choice is the rightmost.
  const [first, second] = await buttons.evaluateAll((all) =>
    all.map((item) => item.getBoundingClientRect().left),
  );
  expect(first).toBeGreaterThan(second);
  if (process.env.PW_SHOT) await page.screenshot({ path: process.env.PW_SHOT });
});
