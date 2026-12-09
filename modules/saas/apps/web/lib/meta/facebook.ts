/**
 * Native Facebook Pages (Phase D, D3a): Facebook Login for Business connect and the Page
 * routes under `/api/v1/tenants/{tenantId}/meta/facebook/...`. Every call goes through
 * `metaFetch`, so CSRF, sign-out on 401 and typed failures are shared.
 */
import { loadMetaSdk } from "../many-channels/meta-sdk";
import { metaFetch, tenantMetaPath } from "./client";
import type { FacebookConnectResult, FacebookPage, MetaAccount } from "./types";

interface ConnectStart {
  app_id: string;
  config_id: string;
  graph_api_version: string;
  state: string;
}

function path(tenantId: string, rest: string): string {
  return tenantMetaPath(tenantId, `facebook/${rest}`);
}

function pagePath(tenantId: string, pageId: string, rest = ""): string {
  return path(tenantId, `pages/${encodeURIComponent(pageId)}${rest}`);
}

export async function listFacebookPages(
  tenantId: string,
): Promise<FacebookPage[]> {
  const result = await metaFetch<{ items: FacebookPage[] }>(
    path(tenantId, "pages"),
  );
  return result?.items ?? [];
}

export function setFacebookPageAi(
  tenantId: string,
  pageId: string,
  aiEnabled: boolean,
): Promise<FacebookPage> {
  return metaFetch<FacebookPage>(pagePath(tenantId, pageId, "/ai-settings"), {
    method: "PATCH",
    body: { ai_enabled: aiEnabled },
  });
}

export function disconnectFacebookPage(
  tenantId: string,
  pageId: string,
): Promise<FacebookPage> {
  return metaFetch<FacebookPage>(pagePath(tenantId, pageId), {
    method: "DELETE",
  });
}

export function hardDeleteFacebookPage(
  tenantId: string,
  pageId: string,
): Promise<void> {
  return metaFetch<void>(pagePath(tenantId, pageId, "/hard"), {
    method: "DELETE",
  });
}

/** A Page in the shared account card shape. */
export function pageAsAccount(page: FacebookPage): MetaAccount {
  return {
    id: page.id,
    platform: "facebook",
    external_id: page.page_id,
    display_name: page.page_name,
    status: page.status,
    settings: { ai_enabled: page.ai_enabled },
  };
}

/**
 * Plain Facebook Login for Business hands the browser a user access token; the server
 * checks it was issued to this app (debug_token) and finds the granted Pages itself.
 */
function facebookLogin(configId: string): Promise<string> {
  return new Promise((resolve, reject) => {
    if (!window.FB) {
      reject(new Error("The Facebook SDK is not loaded."));
      return;
    }
    window.FB.login(
      (response) => {
        const token = response.authResponse?.accessToken;
        if (response.status !== "connected" || !token) {
          reject(new Error("Facebook connection was cancelled."));
          return;
        }
        resolve(token);
      },
      { config_id: configId },
    );
  });
}

/** Start, Facebook login, callback. Throws a MetaError (or Error) when anything fails. */
export async function connectFacebookPages(
  tenantId: string,
): Promise<FacebookConnectResult> {
  const start = await metaFetch<ConnectStart>(path(tenantId, "connect/start"));
  await loadMetaSdk(start.app_id, start.graph_api_version);
  const accessToken = await facebookLogin(start.config_id);
  return metaFetch<FacebookConnectResult>(path(tenantId, "connect/callback"), {
    method: "POST",
    body: { access_token: accessToken, state: start.state },
  });
}
