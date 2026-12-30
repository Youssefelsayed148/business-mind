import { defineConfig } from "@playwright/test";

import { PROJECTS } from "./tests/mobile/projects";

// Phone test harness (docs/PLAN-MOBILE.md, phase 0). Boots the real API and worker on a
// throwaway database (TEST_DATABASE_URL, name ending _test), seeds phone-test data, builds and
// serves the web app, then renders every route at 360 and 430 px with touch (and 1280 px for
// screenshots). Set E2E_PYTHON to a Python with the API requirements installed.
const WEB_PORT = process.env.E2E_WEB_PORT ?? "3100";

export default defineConfig({
  testDir: "./tests/mobile",
  testMatch: /.*\.spec\.ts/,
  retries: 0,
  timeout: 60000,
  workers: 1,
  globalTimeout: 3_600_000,
  globalSetup: "./tests/mobile/setup.ts",
  globalTeardown: "./tests/e2e-api-teardown.ts",
  reporter: [["list"], ["./tests/mobile/reporter.ts"]],
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: "off",
    // Only when the installed browser build differs from the one Playwright expects.
    launchOptions: process.env.PW_CHROMIUM_PATH
      ? { executablePath: process.env.PW_CHROMIUM_PATH }
      : {},
  },
  projects: PROJECTS,
  webServer: {
    command: "npm run build && npm run start -- --port " + WEB_PORT,
    url: `http://127.0.0.1:${WEB_PORT}`,
    reuseExistingServer: process.env.E2E_REUSE_WEB === "1",
    timeout: 240000,
  },
});
