/**
 * Native WhatsApp numbers (Phase D, D2a routes; Phase C web): Embedded Signup connect and
 * the connected numbers under `/api/v1/tenants/{tenantId}/meta/whatsapp/...`. Every call
 * goes through `metaFetch`, so CSRF, sign-out on 401 and typed failures are shared.
 */
import { loadMetaSdk } from "../many-channels/meta-sdk";
import { metaFetch, tenantMetaPath } from "./client";
import type { MetaAccount, WhatsappNumber } from "./types";

/** Answer of `GET .../whatsapp/connect/start` (API `ConnectStartOut`). */
interface ConnectStart {
  app_id: string;
  config_id: string;
  graph_api_version: string;
  state: string;
}

/** What Embedded Signup hands the browser (API `ConnectCallbackIn` without `state`). */
export interface WhatsappSignupResult {
  code: string;
  phone_number_id: string;
  waba_id: string;
}

/** Why the browser part of Embedded Signup did not finish (nothing reached the API). */
export class WhatsappSignupError extends Error {
  constructor(readonly kind: "cancelled" | "no_details" | "sdk") {
    super(`WhatsApp signup did not finish: ${kind}`);
    this.name = "WhatsappSignupError";
  }
}

/** Origins Meta posts the Embedded Signup result from. Anything else is ignored. */
function isMetaOrigin(origin: string): boolean {
  return (
    origin === "https://www.facebook.com" ||
    origin === "https://web.facebook.com"
  );
}

function signupDetails(
  data: unknown,
): { phone_number_id: string; waba_id: string } | null {
  let message: unknown = data;
  if (typeof data === "string") {
    try {
      message = JSON.parse(data);
    } catch {
      return null; // Not JSON, not ours: other things post to the window too.
    }
  }
  if (!message || typeof message !== "object") return null;
  const { type, data: details } = message as {
    type?: unknown;
    data?: { phone_number_id?: unknown; waba_id?: unknown };
  };
  if (type !== "WA_EMBEDDED_SIGNUP" || !details) return null;
  const phone = details.phone_number_id;
  const waba = details.waba_id;
  if (typeof phone !== "string" || typeof waba !== "string" || !phone || !waba)
    return null;
  return { phone_number_id: phone, waba_id: waba };
}

/**
 * WhatsApp Embedded Signup in Meta's popup. The phone number and WhatsApp business account
 * arrive through window.postMessage (type WA_EMBEDDED_SIGNUP, from a facebook.com origin);
 * FB.login() itself only carries the authorization `code`.
 */
export function runWhatsappEmbeddedSignup(
  configId: string,
): Promise<WhatsappSignupResult> {
  return new Promise((resolve, reject) => {
    if (!window.FB) {
      reject(new WhatsappSignupError("sdk"));
      return;
    }
    let details: { phone_number_id: string; waba_id: string } | null = null;
    function onMessage(event: MessageEvent) {
      if (!isMetaOrigin(event.origin)) return;
      details = signupDetails(event.data) ?? details;
    }
    window.addEventListener("message", onMessage);
    window.FB.login(
      (response) => {
        window.removeEventListener("message", onMessage);
        const code = response.authResponse?.code;
        if (!code) {
          reject(new WhatsappSignupError("cancelled"));
          return;
        }
        if (!details) {
          reject(new WhatsappSignupError("no_details"));
          return;
        }
        resolve({ code, ...details });
      },
      {
        config_id: configId,
        response_type: "code",
        override_default_response_type: true,
      },
    );
  });
}

/**
 * Start, Embedded Signup, callback: the API checks every id against Meta's answer and
 * stores the number. Throws `WhatsappSignupError` when the browser part does not finish
 * and `MetaError` when an API call fails.
 */
export async function connectWhatsappNumber(
  tenantId: string,
): Promise<WhatsappNumber> {
  const start = await metaFetch<ConnectStart>(
    path(tenantId, "connect/start"),
  );
  try {
    await loadMetaSdk(start.app_id, start.graph_api_version);
  } catch {
    throw new WhatsappSignupError("sdk");
  }
  const signup = await runWhatsappEmbeddedSignup(start.config_id);
  return metaFetch<WhatsappNumber>(path(tenantId, "connect/callback"), {
    method: "POST",
    body: { ...signup, state: start.state },
  });
}

function path(tenantId: string, rest: string): string {
  return tenantMetaPath(tenantId, `whatsapp/${rest}`);
}

function accountPath(tenantId: string, accountId: string, rest = ""): string {
  return path(tenantId, `accounts/${encodeURIComponent(accountId)}${rest}`);
}

export async function listWhatsappNumbers(
  tenantId: string,
): Promise<WhatsappNumber[]> {
  const result = await metaFetch<{ items: WhatsappNumber[] }>(
    path(tenantId, "accounts"),
  );
  return result?.items ?? [];
}

export function setWhatsappNumberAi(
  tenantId: string,
  accountId: string,
  aiEnabled: boolean,
): Promise<WhatsappNumber> {
  return metaFetch<WhatsappNumber>(
    accountPath(tenantId, accountId, "/ai-settings"),
    { method: "PATCH", body: { ai_enabled: aiEnabled } },
  );
}

export function disconnectWhatsappNumber(
  tenantId: string,
  accountId: string,
): Promise<WhatsappNumber> {
  return metaFetch<WhatsappNumber>(accountPath(tenantId, accountId), {
    method: "DELETE",
  });
}

export function hardDeleteWhatsappNumber(
  tenantId: string,
  accountId: string,
): Promise<void> {
  return metaFetch<void>(accountPath(tenantId, accountId, "/hard"), {
    method: "DELETE",
  });
}

/** The name people know a number by: its display name and the number itself. */
export function whatsappNumberName(number: WhatsappNumber): string {
  const phone = number.display_phone_number;
  if (!phone) return number.display_name || number.phone_number_id;
  return number.display_name ? `${number.display_name} · ${phone}` : phone;
}

/** A number in the shared account card shape. */
export function whatsappNumberAsAccount(number: WhatsappNumber): MetaAccount {
  return {
    id: number.id,
    platform: "whatsapp",
    external_id: number.phone_number_id,
    display_name: whatsappNumberName(number),
    status: number.status,
    settings: { ai_enabled: number.ai_enabled },
  };
}
