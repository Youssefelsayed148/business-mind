/**
 * Native Instagram (Phase D, D5a API, D5c web): connect through Unified Login or Instagram
 * Login and the account routes under `/api/v1/tenants/{tenantId}/meta/instagram/...`.
 * Every call goes through `metaFetch`, so CSRF, sign-out on 401 and typed failures are shared.
 *
 * Connect is a full-page redirect: `connect/start` returns Meta's login URL and a single-use
 * state; Meta sends the browser back to the callback page (`/connect/instagram`, the
 * server's INSTAGRAM_OAUTH_REDIRECT_URI) with `code` and `state`; that page posts both to
 * `connect/callback`. The organization and the page to return to are kept in this tab's
 * sessionStorage under the state, so the callback page knows where to post. No token ever
 * reaches the browser.
 */
import { metaFetch, tenantMetaPath } from "./client";
import type {
  InstagramAccount,
  InstagramConnectResult,
  InstagramConnectStart,
  InstagramLoginMode,
  InstagramMediaPage,
  MetaAccount,
} from "./types";

/** Path of the web page Meta redirects to (set INSTAGRAM_OAUTH_REDIRECT_URI to it). */
export const INSTAGRAM_CALLBACK_PATH = "/connect/instagram";

const PENDING_PREFIX = "bm.meta.instagram.connect.";

/** What the callback page needs to finish a connect started in this tab. */
export interface InstagramPendingConnect {
  tenantId: string;
  accountId: string | null;
  returnTo: string;
}

function path(tenantId: string, rest: string): string {
  return tenantMetaPath(tenantId, `instagram/${rest}`);
}

function accountPath(tenantId: string, accountId: string, rest = ""): string {
  return path(tenantId, `accounts/${encodeURIComponent(accountId)}${rest}`);
}

export async function listInstagramAccounts(
  tenantId: string,
): Promise<InstagramAccount[]> {
  const result = await metaFetch<{ items: InstagramAccount[] }>(
    path(tenantId, "accounts"),
  );
  return result?.items ?? [];
}

export function getInstagramAccount(
  tenantId: string,
  accountId: string,
): Promise<InstagramAccount> {
  return metaFetch<InstagramAccount>(accountPath(tenantId, accountId));
}

export function setInstagramAi(
  tenantId: string,
  accountId: string,
  aiEnabled: boolean,
): Promise<InstagramAccount> {
  return metaFetch<InstagramAccount>(
    accountPath(tenantId, accountId, "/ai-settings"),
    { method: "PATCH", body: { ai_enabled: aiEnabled } },
  );
}

export function disconnectInstagramAccount(
  tenantId: string,
  accountId: string,
): Promise<InstagramAccount> {
  return metaFetch<InstagramAccount>(accountPath(tenantId, accountId), {
    method: "DELETE",
  });
}

export function hardDeleteInstagramAccount(
  tenantId: string,
  accountId: string,
): Promise<void> {
  return metaFetch<void>(accountPath(tenantId, accountId, "/hard"), {
    method: "DELETE",
  });
}

/** One page of the account's posts; pass `after` (the last `next_cursor`) for the next. */
export function listInstagramMedia(
  tenantId: string,
  accountId: string,
  after?: string | null,
  limit = 12,
): Promise<InstagramMediaPage> {
  const query = new URLSearchParams({ limit: String(limit) });
  if (after) query.set("after", after);
  return metaFetch<InstagramMediaPage>(
    accountPath(tenantId, accountId, `/media?${query.toString()}`),
  );
}

/** An Instagram account in the shared account card shape. */
export function instagramAsAccount(account: InstagramAccount): MetaAccount {
  return {
    id: account.id,
    platform: "instagram",
    external_id: account.ig_user_id,
    display_name: account.username ? `@${account.username}` : account.ig_user_id,
    status: account.status,
    settings: { ai_enabled: account.ai_enabled },
  };
}

/** Only a path inside the app may be returned to (never another origin). */
export function safeReturnPath(value: unknown, fallback: string): string {
  return typeof value === "string" &&
    /^\/(app|platform)(\/|$)/.test(value) &&
    !value.startsWith("//") &&
    !value.includes("\\")
    ? value
    : fallback;
}

function storage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage;
  } catch {
    return null;
  }
}

/** Read and forget the pending connect of `state` (single use, like the state itself). */
export function takePendingInstagramConnect(
  state: string,
): InstagramPendingConnect | null {
  const store = storage();
  if (!store || !state) return null;
  const key = PENDING_PREFIX + state;
  const raw = store.getItem(key);
  store.removeItem(key);
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as Partial<InstagramPendingConnect>;
    if (typeof value.tenantId !== "string" || !value.tenantId) return null;
    return {
      tenantId: value.tenantId,
      accountId: typeof value.accountId === "string" ? value.accountId : null,
      returnTo: safeReturnPath(
        value.returnTo,
        `/app/${encodeURIComponent(value.tenantId)}/instagram`,
      ),
    };
  } catch {
    return null;
  }
}

/**
 * Ask the API for Meta's login URL (`login` picks the flow; `accountId` reconnects that
 * account only), remember where to come back, then leave the page for Meta.
 * Throws a MetaError when start fails; on success the browser navigates away.
 */
export async function startInstagramConnect(
  tenantId: string,
  options: {
    login?: InstagramLoginMode;
    accountId?: string;
    /** Connect only this one of the accounts the login shares. */
    igUserId?: string;
    returnTo?: string;
    /** Test seam: where to send the browser (default: window.location.assign). */
    navigate?: (url: string) => void;
  } = {},
): Promise<InstagramConnectStart> {
  const query = new URLSearchParams();
  if (options.login) query.set("login", options.login);
  if (options.accountId) query.set("account_id", options.accountId);
  if (options.igUserId) query.set("ig_user_id", options.igUserId);
  const suffix = query.toString() ? `?${query.toString()}` : "";
  const start = await metaFetch<InstagramConnectStart>(
    path(tenantId, `connect/start${suffix}`),
  );
  const pending: InstagramPendingConnect = {
    tenantId,
    accountId: options.accountId ?? null,
    returnTo: safeReturnPath(
      options.returnTo,
      `/app/${encodeURIComponent(tenantId)}/instagram`,
    ),
  };
  storage()?.setItem(PENDING_PREFIX + start.state, JSON.stringify(pending));
  // Only Meta's https login pages are followed; anything else is refused.
  if (!/^https:\/\/([a-z0-9-]+\.)*(facebook|instagram)\.com\//.test(start.authorize_url)) {
    throw new Error("Unexpected Instagram login address.");
  }
  (options.navigate ?? ((url: string) => window.location.assign(url)))(
    start.authorize_url,
  );
  return start;
}

/** Finish the connect: post Meta's `code` and the state to the tenant's callback route. */
export function finishInstagramConnect(
  tenantId: string,
  code: string,
  state: string,
): Promise<InstagramConnectResult> {
  return metaFetch<InstagramConnectResult>(path(tenantId, "connect/callback"), {
    method: "POST",
    body: { code, state },
  });
}
