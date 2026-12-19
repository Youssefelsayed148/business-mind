import { appendFileSync, existsSync, mkdirSync, readFileSync } from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { measure, type Finding } from "./checks";
import { loadSeed, RESULTS_FILE, SCREEN_DIR, statePath } from "./context";
import { ROUTES } from "./routes";

// Baseline: finding counts known today, per project and route. A run fails only on a finding
// beyond the baseline (a regression). MOBILE_STRICT=1 ignores the baseline: every finding fails.
// MOBILE_WRITE_BASELINE=1 rewrites the file from this run (do it after a fix, and say so in the PR).
const BASELINE_FILE = path.join(__dirname, "baseline.json");
const STRICT = process.env.MOBILE_STRICT === "1";
const baseline: Record<string, Record<string, number>> = existsSync(BASELINE_FILE)
  ? (JSON.parse(readFileSync(BASELINE_FILE, "utf-8")) as Record<string, Record<string, number>>)
  : {};

const only = process.env.MOBILE_ROUTES ? new RegExp(process.env.MOBILE_ROUTES) : null;

for (const route of ROUTES) {
  if (only && !only.test(route.id)) continue;
  test(`${route.id}`, async ({ browser }, info) => {
    const seed = loadSeed();
    const target = route.path(seed);
    test.skip(target === null, `no seed data for ${route.id}`);
    const project = info.project.name;
    const ctx = await browser.newContext({
      ...info.project.use,
      storageState: route.role === "public" ? undefined : statePath(route.role),
    });
    const page = await ctx.newPage();
    try {
      await page.goto(target as string, { waitUntil: "load" });
      await page.waitForLoadState("networkidle", { timeout: 2500 }).catch(() => undefined);
      if (route.act) await route.act(page, seed);
      await page.waitForTimeout(400);

      // Measure first; the screenshot changes the viewport height.
      const findings: Finding[] = project.startsWith("desktop") ? [] : await measure(page);
      const dir = path.join(SCREEN_DIR, project);
      mkdirSync(dir, { recursive: true });
      // Full page = grow the viewport to the page height. (Playwright's own fullPage option resets
      // the touch emulation, so `pointer: coarse` rules would be missing from the picture.)
      const size = page.viewportSize() as { width: number; height: number };
      const total = await page.evaluate(() => document.documentElement.scrollHeight);
      await page.setViewportSize({ width: size.width, height: Math.min(Math.max(total, size.height), 12000) });
      await page.waitForTimeout(150);
      await page.screenshot({ path: path.join(dir, `${route.id}.png`) });
      if (project.startsWith("desktop")) return; // screenshots only
      appendFileSync(
        RESULTS_FILE,
        JSON.stringify({ project, route: route.id, url: page.url(), findings }) + "\n",
      );

      const key = `${project}|${route.id}`;
      const known = STRICT ? {} : (baseline[key] ?? {});
      // A finding is new when its code appears more often than the baseline allows.
      const seen: Record<string, number> = {};
      const fresh = findings.filter((f) => {
        seen[f.code] = (seen[f.code] ?? 0) + 1;
        return seen[f.code] > (known[f.code] ?? 0);
      });
      for (const f of findings) {
        info.annotations.push({ type: f.code, description: f.detail });
      }
      expect(
        fresh,
        `New phone-layout failures (not in the baseline): ${fresh.map((f) => `${f.code}: ${f.detail}`).join("\n")}`,
      ).toEqual([]);
    } finally {
      await ctx.close();
    }
  });
}
