/**
 * Mock API for native Meta screens (Phase D, D-web). Every request under /api/v1 is
 * answered here (page.route): no database, worker, Many or Meta. Channel lanes reuse
 * `mockMetaApi` and add their own routes through `extra`. With `metaNative: false` every
 * native Meta route answers 404, as the API does while META_NATIVE_ENABLED is off (D8).
 */
import type { Page, Route } from "@playwright/test";

import type { MetaAccount } from "../lib/meta/types";

export const META_TENANT = "11111111-1111-4111-8111-111111111111";

export const META_ACCOUNTS: MetaAccount[] = [
  {
    id: "acc-wa-1",
    platform: "whatsapp",
    external_id: "109876543210",
    display_name: "Acme support line",
    status: "connected",
    settings: { ai_enabled: true },
  },
  {
    id: "acc-fb-1",
    platform: "facebook",
    external_id: "555000111",
    display_name: "Acme Store Page",
    status: "needs_reauth",
    settings: {},
  },
];

export type MetaOrgRole = "owner" | "admin" | "manager" | "agent" | "viewer";

export interface MetaMockOptions {
  /** `meta_native` in GET /auth/config. Default true. */
  metaNative?: boolean;
  role?: MetaOrgRole;
  /** Answers of GET /tenants/{t}/meta/accounts, one per call; the last one repeats. */
  accounts?: (MetaAccount[] | { status: number; code?: string })[];
  /** Every request as "METHOD path" (path relative to /api/v1/). */
  calls?: string[];
  /** Lane hook: return true when it answered the route itself. */
  extra?: (route: Route, path: string) => Promise<boolean> | boolean;
}

const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});

/** Native Meta routes (relative to /api/v1/): 404 while the flag is off. */
const NATIVE_ROUTE = /^(tenants\/[^/]+\/meta\/|platform\/meta\/)/;

export async function mockMetaApi(page: Page, options: MetaMockOptions = {}) {
  const role = options.role ?? "admin";
  const answers = options.accounts ?? [META_ACCOUNTS];
  let accountCalls = 0;
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace("/api/v1/", "");
    options.calls?.push(`${request.method()} ${path}`);
    if (options.metaNative === false && NATIVE_ROUTE.test(path))
      return route.fulfill(
        json({ error: { code: "NOT_FOUND", message: "Not Found" } }, 404),
      );
    if (options.extra && (await options.extra(route, path))) return;
    if (path === "auth/config")
      return route.fulfill(
        json({ self_serve_signup: false, meta_native: options.metaNative ?? true }),
      );
    if (path === "auth/me")
      return route.fulfill(
        json({
          id: "meta-user",
          email: "meta@example.com",
          is_platform_staff: false,
          memberships: [
            {
              tenant_id: META_TENANT,
              tenant_name: "Acme",
              tenant_slug: "acme",
              role: role === "viewer" ? "viewer" : "admin",
              status: "active",
            },
          ],
        }),
      );
    if (path === `tenants/${META_TENANT}/summary`)
      return route.fulfill(json({ role }));
    if (path === `tenants/${META_TENANT}/meta/accounts`) {
      const answer = answers[Math.min(accountCalls, answers.length - 1)];
      accountCalls += 1;
      if (Array.isArray(answer))
        return route.fulfill(json({ accounts: answer }));
      return route.fulfill(
        json(
          {
            error: {
              code: answer.code ?? "ERROR",
              message: "mocked failure",
              request_id: "req-mock",
            },
          },
          answer.status,
        ),
      );
    }
    return route.fulfill(json({}));
  });
}
