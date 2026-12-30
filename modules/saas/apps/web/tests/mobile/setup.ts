/** Global setup for the phone harness: API + worker on a throwaway database, seed, logins. */
import { spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

import { request } from "@playwright/test";

import { API_DIR, resolvePython } from "../e2e-api-common";
import globalSetup from "../e2e-api-setup";
import { API_URL, RESULTS_FILE, SEED_FILE, STATE_DIR, type Seed } from "./context";

function fernetKey(): string {
  return `${randomBytes(32).toString("base64url")}=`;
}

export default async function setup(): Promise<void> {
  const base = process.env.TEST_DATABASE_URL;
  if (!base || !/^postgresql(\+\w+)?:\/\//.test(base)) {
    throw new Error("Set TEST_DATABASE_URL=postgresql://... (a throwaway database ending _test).");
  }
  if (process.env.APP_ENV !== "test") throw new Error("Set APP_ENV=test.");
  const u = new URL(base.replace(/^postgresql\+\w+:/, "postgresql:"));
  if (!u.pathname.replace("/", "").endsWith("_test")) {
    throw new Error(`Refusing database ${u.pathname}: the name must end in _test.`);
  }
  console.log(`[mobile] database host=${u.hostname}:${u.port} name=${u.pathname.slice(1)}`);

  // Features the phone pages need, local only. Values are throwaway.
  Object.assign(process.env, {
    DATABASE_URL: base,
    META_NATIVE_ENABLED: "true",
    IDENTITY_V2_ENABLED: "true",
    CLIENT_OWNED_BOTS_ENABLED: "true",
    ASSISTANT_ENABLED: "true",
    ASSISTANT_SIGNING_KEY: randomBytes(40).toString("base64url"),
    MCP_ENABLED: "true",
    MCP_OAUTH_ENABLED: "true",
    ENTITLEMENTS_ENFORCED: "true",
    ONBOARDING_WIZARD_ENABLED: "true",
    DATA_UNIFICATION_ENABLED: "true", // /contacts/links (people across channels)
    COOKIE_SECURE: "false",
    MFA_SECRET_ENCRYPTION_KEYS: fernetKey(),
    UVICORN_LOG_LEVEL: "warning",
    META_TOKEN_ENCRYPTION_KEYS: fernetKey(),
  });

  await globalSetup();
  const dbUrl = process.env.E2E_DATABASE_URL;
  if (!dbUrl) throw new Error("The API setup did not export E2E_DATABASE_URL.");

  mkdirSync(STATE_DIR, { recursive: true });
  writeFileSync(RESULTS_FILE, "");
  const seed = spawnSync(
    resolvePython(),
    [path.join(__dirname, "seed.py"), API_URL, SEED_FILE],
    {
      cwd: API_DIR,
      env: { ...process.env, DATABASE_URL: dbUrl, PYTHONPATH: API_DIR },
      stdio: "inherit",
    },
  );
  if (seed.status !== 0) throw new Error("Seeding the phone-test data failed.");

  const data = JSON.parse(
    (await import("node:fs")).readFileSync(SEED_FILE, "utf-8"),
  ) as Seed;
  const webBase = `http://127.0.0.1:${process.env.E2E_WEB_PORT ?? "3100"}`;
  for (const role of ["owner", "staff", "viewer", "editor"] as const) {
    // Log in through the web origin so the session cookies belong to the web app.
    const ctx = await request.newContext({ baseURL: webBase });
    const res = await ctx.post("/api/v1/auth/login", {
      data: { email: data.emails[role], password: data.password },
    });
    if (!res.ok()) throw new Error(`Login for ${role} failed: ${res.status()}`);
    await ctx.storageState({ path: path.join(STATE_DIR, `${role}.json`) });
    await ctx.dispose();
  }
  writeFileSync(path.join(STATE_DIR, ".ready"), String(Date.now()));
}
