import { expect, test, type Page } from "@playwright/test";

import { loadSeed, statePath } from "./context";

// Phase 5 phone spec: the main action of four more pages works on a phone. Each phone project
// uses its own seeded data (invitation, token name, approval, keyword) so reruns never collide.

const width = (info: { project: { name: string } }) =>
  info.project.name === "phone-360" ? "360" : "430";

/** The control is fully inside the screen. */
async function inside(page: Page, locator: ReturnType<Page["locator"]>) {
  await locator.scrollIntoViewIfNeeded();
  const box = await locator.boundingBox();
  expect(box, "control has a box").not.toBeNull();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(page.viewportSize()!.width);
}

test("accept invitation: create the account and join", async ({
  browser,
}, info) => {
  test.skip(info.project.name.startsWith("desktop"), "phone flow");
  const seed = loadSeed();
  const link = seed[`invite_link_${width(info)}`] as string;
  const ctx = await browser.newContext({ ...info.project.use });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  try {
    await page.goto(link);
    const create = page.getByTestId("create-account");
    await expect(create).toBeVisible();
    await page.locator('input[name="new-password"]').fill(seed.password);
    await page.locator('input[name="confirm-password"]').fill(seed.password);
    const submit = create.getByRole("button", {
      name: "Create account and join",
    });
    await inside(page, submit);
    await submit.click();
    await expect(page.getByText(/You joined/)).toBeVisible();
    await inside(
      page,
      page.getByRole("link", { name: "Go to your dashboard" }),
    );
  } finally {
    await ctx.close();
  }
});

test("account: create an AI access token and see it once", async ({
  browser,
}, info) => {
  test.skip(info.project.name.startsWith("desktop"), "phone flow");
  const ctx = await browser.newContext({
    ...info.project.use,
    storageState: statePath("owner"),
  });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  try {
    await page.goto("/account");
    const panel = page.getByTestId("ai-access-panel");
    await panel
      .getByLabel("Token name")
      .fill(`Phone ${width(info)} test token`);
    await panel
      .getByRole("checkbox", { name: /Al-Nour/ })
      .first()
      .check();
    const create = panel.getByRole("button", { name: "Create token" });
    await inside(page, create);
    await create.click();
    const created = page.getByTestId("ai-token-created");
    await expect(created).toBeVisible();
    await expect(created.locator("input").first()).toHaveValue(/^bm_/);
    await inside(page, created.locator("input").first());
  } finally {
    await ctx.close();
  }
});

test("AI approvals: reject a waiting action", async ({ browser }, info) => {
  test.skip(info.project.name.startsWith("desktop"), "phone flow");
  // One waiting action per phone project: 360 rejects "update bot", 430 rejects "create campaign".
  const tool =
    info.project.name === "phone-360" ? "update bot" : "create campaign";
  const ctx = await browser.newContext({
    ...info.project.use,
    storageState: statePath("owner"),
  });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  try {
    await page.goto("/account/ai-approvals");
    const row = page
      .getByTestId("ai-pending")
      .filter({ has: page.getByRole("heading", { name: tool, exact: true }) });
    await expect(row).toBeVisible();
    const approve = row.getByRole("button", { name: "Approve" });
    const reject = row.getByRole("button", { name: "Reject" });
    await inside(page, approve);
    await inside(page, reject);
    await reject.click();
    await expect(page.getByText("Rejected. Nothing happened.")).toBeVisible();
    await expect(
      page
        .getByTestId("ai-pending")
        .filter({
          has: page.getByRole("heading", { name: tool, exact: true }),
        }),
    ).toHaveCount(0);
  } finally {
    await ctx.close();
  }
});

test("automation detail: add and remove a keyword, test a comment", async ({
  browser,
}, info) => {
  test.skip(info.project.name.startsWith("desktop"), "phone flow");
  const seed = loadSeed();
  const keyword = `flow${width(info)}kw`;
  const ctx = await browser.newContext({
    ...info.project.use,
    storageState: statePath("owner"),
  });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  try {
    await page.goto(`/app/${seed.tenant_id}/automations/${seed.automation_id}`);
    const add = page.getByTestId("automation-keyword-add");
    await add.getByLabel("New keyword").fill(keyword);
    await inside(page, add.getByRole("button", { name: "Add keyword" }));
    await add.getByRole("button", { name: "Add keyword" }).click();
    const list = page.getByTestId("automation-keywords");
    await expect(list.getByText(keyword)).toBeVisible();

    const sim = page.getByTestId("automation-simulate");
    await sim.locator('input[name="comment_text"]').fill(`please send ${keyword}`);
    await inside(page, sim.getByRole("button", { name: "Test" }));
    await sim.getByRole("button", { name: "Test" }).click();
    await expect(page.getByTestId("automation-simulation")).toContainText(
      keyword,
    );
    await expect(page.getByTestId("automation-simulation")).toContainText(
      "Matches keyword",
    );

    const remove = page.getByRole("button", { name: `Remove ${keyword}` });
    await inside(page, remove);
    await remove.click();
    await expect(list.getByText(keyword)).toHaveCount(0);
  } finally {
    await ctx.close();
  }
});
