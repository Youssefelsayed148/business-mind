import { defineConfig, devices } from "@playwright/test";

// v2 agent UI smoke: pages only, API answers are mocked in the spec (no database, no Meta, no mail).
const PORT = process.env.AGENT_WEB_PORT ?? "3214";

export default defineConfig({
  testDir: "./tests",
  testMatch: /v2-agent\.spec\.ts/,
  retries: 0,
  timeout: 30000,
  workers: 1,
  use: { baseURL: `http://127.0.0.1:${PORT}` },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        // The sandbox ships its own Chromium build; AGENT_CHROMIUM overrides the path.
        launchOptions: {
          executablePath:
            process.env.AGENT_CHROMIUM ?? "/opt/pw-browsers/chromium",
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
