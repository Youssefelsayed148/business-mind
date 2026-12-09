import { defineConfig, devices } from "@playwright/test";

// Phase B4 billing shells: every API request is mocked in the spec (tests/pb-billing-shell.spec.ts);
// no database, worker or payment provider. Only the Next app is built and started.
const PORT = process.env.PB_WEB_PORT ?? "3115";

export default defineConfig({
  testDir: "./tests",
  testMatch: /pb-.*\.spec\.ts/,
  retries: 0,
  workers: 1,
  timeout: 30000,
  globalTimeout: 600000,
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "retain-on-failure" },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        // The sandbox ships its own Chromium build; PB_CHROMIUM overrides the path.
        launchOptions: {
          executablePath:
            process.env.PB_CHROMIUM ?? "/opt/pw-browsers/chromium",
        },
      },
    },
  ],
  webServer: {
    command: `npm run build && npm run start -- --port ${PORT}`,
    url: `http://127.0.0.1:${PORT}`,
    reuseExistingServer: false,
    timeout: 240000,
  },
});
