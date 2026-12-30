import { expect, test } from "@playwright/test";

import { loadSeed } from "./context";

// Phase 7 phone spec: the widget on a real customer-style host page (a different origin from the
// app, long page, the real loader script tag). It opens as a panel that fits the screen, the
// composer is reachable with a 16px font, and the panel closes again.
test("widget on a host page: open, type, close", async ({ browser }, info) => {
  test.skip(info.project.name.startsWith("desktop"), "phone flow");
  const seed = loadSeed();
  test.skip(!seed.locator, "no widget locator seeded");
  const base = String(info.project.use.baseURL);
  const ctx = await browser.newContext({ ...info.project.use });
  const page = await ctx.newPage();
  page.setDefaultTimeout(10000);
  // Chrome blocks a page on another origin from loading a loopback script (Local Network Access),
  // so the stand-in customer page is served on the app origin (like /widget/sample does). It is a
  // bare page with a long body and the real script tag, not an app page. A truly cross-origin
  // embed is covered by the owner's real-phone checklist.
  const host = `${base}/host-page`;
  await ctx.route(host, (route) =>
    route.fulfill({
      contentType: "text/html",
      body: `<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>Al Nour</title></head>
<body style="margin:0;font-family:sans-serif"><h1>Al Nour Bakery</h1>${"<p>Fresh bread every morning, delivered across the city.</p>".repeat(40)}
<script src="${base}/widget/v1/loader.js" data-locator="${seed.locator}"></script></body></html>`,
    }),
  );
  try {
    await page.goto(host);
    const bubble = page.getByTestId("widget-bubble");
    await expect(bubble).toBeVisible();
    const vp = page.viewportSize()!;
    const b = (await bubble.boundingBox())!;
    expect(b.x).toBeGreaterThanOrEqual(0);
    expect(b.x + b.width).toBeLessThanOrEqual(vp.width);
    expect(b.y + b.height).toBeLessThanOrEqual(vp.height);
    await bubble.click();
    const frame = page.getByTestId("widget-frame");
    await expect(frame).toBeVisible();
    await page.waitForTimeout(600); // let the open animation finish
    const f = (await frame.boundingBox())!;
    expect(f.x).toBeGreaterThanOrEqual(0);
    expect(f.x + f.width).toBeLessThanOrEqual(vp.width);
    expect(f.y).toBeGreaterThanOrEqual(0);
    expect(f.y + f.height).toBeLessThanOrEqual(vp.height + 1);
    const inner = page.frameLocator('[data-testid="widget-frame"]');
    const input = inner.getByTestId("widget-input");
    await expect(input).toBeVisible();
    const size = await input.evaluate((el) => parseFloat(getComputedStyle(el).fontSize));
    expect(size).toBeGreaterThanOrEqual(16);
    await input.fill("Do you open on Fridays?");
    await page.screenshot({ path: `tests/mobile/screens/widget-host-${info.project.name}.png` });
    const ib = (await input.boundingBox())!;
    expect(ib.x + ib.width).toBeLessThanOrEqual(vp.width);
    expect(ib.y + ib.height).toBeLessThanOrEqual(vp.height);
    await inner.getByTestId("widget-close").click();
    await expect(frame).toBeHidden();
    await expect(bubble).toBeVisible();
  } finally {
    await ctx.close();
  }
});
