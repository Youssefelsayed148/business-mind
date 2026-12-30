/** AI access UI smoke: web build only, API mocked in the spec (no database). */
import { defineConfig, devices } from "@playwright/test";

const PORT = process.env.E2E_WEB_PORT ?? "3100";

export default defineConfig({
  testDir: "./tests",
  testMatch: "ai-access.spec.ts",
  workers: 1,
  use: { baseURL: `http://127.0.0.1:${PORT}` },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: "npm run build && npm run start -- --port " + PORT,
    url: `http://127.0.0.1:${PORT}`,
    reuseExistingServer: false,
    timeout: 180000,
  },
});
