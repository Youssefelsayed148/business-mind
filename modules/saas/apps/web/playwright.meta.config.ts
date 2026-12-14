import { defineConfig, devices } from "@playwright/test";

// D-web (Phase D) UI smoke: every API request is mocked in the spec (tests/meta-fixtures.ts);
// no database, worker, Many or Meta. Only the Next app is built and started.
const PORT = process.env.META_WEB_PORT ?? "3103";
// D4b: the /platform layout asks "who am I" on the server; a stub answers it (as in
// playwright.w7.config.ts) so the staff pages render with their API calls mocked in the spec.
const GUARD_PORT = process.env.META_GUARD_PORT ?? String(Number(PORT) + 1000);

export default defineConfig({
  testDir: "./tests",
  testMatch: /meta-.*\.spec\.ts/,
  retries: 0,
  workers: 1,
  timeout: 30000,
  globalTimeout: 600000,
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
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
