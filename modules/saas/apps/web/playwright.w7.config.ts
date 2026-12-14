import { existsSync } from "node:fs";

import { defineConfig, devices } from "@playwright/test";

// W7 UI smoke: pages only, API answers are mocked in the spec (no database, no Meta, no mail).
const PORT = process.env.W7_WEB_PORT ?? "3205";
const GUARD_PORT = process.env.W7_GUARD_PORT ?? "3295";
const SANDBOX_CHROMIUM = "/opt/pw-browsers/chromium";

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
        // The sandbox ships its own Chromium build; elsewhere Playwright uses its own.
        // W7_CHROMIUM overrides the path.
        launchOptions: {
          executablePath:
            process.env.W7_CHROMIUM ??
            (existsSync(SANDBOX_CHROMIUM) ? SANDBOX_CHROMIUM : undefined),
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
      command: `npm run build && npm run start -- --port ${PORT}`,
      // `env`, not a `VAR=value` prefix: the prefix does not work on Windows.
      env: { PLATFORM_GUARD_ORIGIN: `http://127.0.0.1:${GUARD_PORT}` },
      url: `http://127.0.0.1:${PORT}`,
      reuseExistingServer: false,
      timeout: 240000,
    },
  ],
});
