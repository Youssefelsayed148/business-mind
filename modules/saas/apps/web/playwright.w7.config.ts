import { defineConfig, devices } from "@playwright/test";

// W7 UI smoke: pages only, API answers are mocked in the spec (no database, no Meta, no mail).
const PORT = process.env.W7_WEB_PORT ?? "3205";
const GUARD_PORT = process.env.W7_GUARD_PORT ?? "3295";

export default defineConfig({
  testDir: "./tests",
  testMatch: /w7-console\.spec\.ts/,
  retries: 0,
  timeout: 30000,
  workers: 1,
  use: { baseURL: `http://127.0.0.1:${PORT}` },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        // The sandbox ships its own Chromium build; W7_CHROMIUM overrides the path.
        launchOptions: {
          executablePath:
            process.env.W7_CHROMIUM ?? "/opt/pw-browsers/chromium",
        },
      },
    },
  ],
  // The /platform layout asks the API "who am I" on the server. A stub answers it so no real API,
  // database or login is needed; the page content itself is mocked in the spec.
  webServer: [
    {
      command: `node -e "require('http').createServer((q,r)=>{r.setHeader('content-type','application/json');r.end('{}')}).listen(${GUARD_PORT},'127.0.0.1')"`,
      url: `http://127.0.0.1:${GUARD_PORT}`,
      reuseExistingServer: false,
    },
    {
      command: `npm run build && PLATFORM_GUARD_ORIGIN=http://127.0.0.1:${GUARD_PORT} npm run start -- --port ${PORT}`,
      url: `http://127.0.0.1:${PORT}`,
      reuseExistingServer: false,
      timeout: 240000,
    },
  ],
});
