import { defineConfig, devices } from "@playwright/test";

// W6 UI smoke: pages only, API answers are mocked in the spec (no database, no Meta, no mail).
const PORT = process.env.W6_WEB_PORT ?? "3204";

export default defineConfig({
  testDir: "./tests",
  testMatch: /w6-assistant\.spec\.ts/,
  retries: 0,
  timeout: 30000,
  workers: 1,
  use: { baseURL: `http://127.0.0.1:${PORT}` },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        // The sandbox ships its own Chromium build; W6_CHROMIUM overrides the path.
        launchOptions: {
          executablePath:
            process.env.W6_CHROMIUM ?? "/opt/pw-browsers/chromium",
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
