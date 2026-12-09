import { defineConfig, devices } from "@playwright/test";

// D-web (Phase D) UI smoke: every API request is mocked in the spec (tests/meta-fixtures.ts);
// no database, worker, Many or Meta. Only the Next app is built and started.
const PORT = process.env.META_WEB_PORT ?? "3103";

export default defineConfig({
  testDir: "./tests",
  testMatch: /meta-shell\.spec\.ts/,
  retries: 0,
  workers: 1,
  timeout: 30000,
  globalTimeout: 600000,
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `npm run build && npm run start -- --port ${PORT}`,
    url: `http://127.0.0.1:${PORT}`,
    reuseExistingServer: false,
    timeout: 240000,
  },
});
