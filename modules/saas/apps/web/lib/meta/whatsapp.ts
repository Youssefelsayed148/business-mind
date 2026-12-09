/**
 * Native WhatsApp numbers (Phase D, D2a routes; Phase C web): the connected numbers under
 * `/api/v1/tenants/{tenantId}/meta/whatsapp/accounts`. Every call goes through `metaFetch`,
 * so CSRF, sign-out on 401 and typed failures are shared.
 */
import { metaFetch, tenantMetaPath } from "./client";
import type { MetaAccount, WhatsappNumber } from "./types";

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
