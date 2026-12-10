/**
 * Native WhatsApp outreach (Phase D, D2b): contacts and consent, templates, QR codes and the
 * opt-in link under `/api/v1/tenants/{tenantId}/meta/whatsapp/...`, plus the public opt-in
 * endpoint `/api/meta/whatsapp/opt-in/{token}`. Tenant calls go through `metaFetch` (CSRF,
 * sign-out on 401, typed failures); the CSV import is multipart and posts itself.
 * Answers are returned in the shapes the WhatsApp pages already use (`lib/whatsapp-types`).
 */
import { ApiError, csrfHeader, rememberCsrfFrom } from "../api";
import type {
  WhatsappAccount,
  WhatsappContact,
  WhatsappContactDetail,
  WhatsappQrCode,
  WhatsappTemplate,
} from "../whatsapp-types";
import { MetaError, metaFetch, tenantMetaPath } from "./client";

/** A contact as the native API answers it (`account_id` is the Business Mind account). */
interface NativeContact extends Omit<WhatsappContact, "whatsapp_account_id"> {
  account_id: string;
}

interface NativeContactDetail extends NativeContact {
  consent_history: WhatsappContactDetail["consent_history"];
}

interface NativeTemplate extends Omit<WhatsappTemplate, "whatsapp_account_id"> {
  account_id: string;
}

/** `GET .../meta/whatsapp/accounts` (D2a). */
interface NativeAccount {
  id: string;
  phone_number_id: string;
  whatsapp_business_account_id: string | null;
  display_name: string;
  display_phone_number: string | null;
  status: string;
  opt_in_keywords: string[] | null;
}

export interface WhatsappImportResult {
  imported: number;
  created: number;
  deduplicated: number;
  invalid: number;
}

export interface WhatsappContactFilter {
  accountId?: string;
  consent?: string;
  search?: string;
  cursor?: string;
  limit?: number;
}

export interface WhatsappTestSendResult {
  accepted: boolean;
  reason_code: string | null;
  provider_message_id: string | null;
}

export interface WhatsappTemplateInput {
  name: string;
  language: string;
  category: string;
  components: Record<string, unknown>[];
}

export interface WhatsappOptInLink {
  url: string;
  expires_at: string;
  rotated: boolean;
  older_links_revoked: boolean;
}

export interface WhatsappPublicOptInResult {
  accepted: boolean;
  message: string;
  click_to_chat_url: string | null;
}

export type TemplateVariables = string[] | Record<string, string>;

function path(tenantId: string, rest: string): string {
  return tenantMetaPath(tenantId, `whatsapp/${rest}`);
}

function id(value: string): string {
  return encodeURIComponent(value);
}

function contact(row: NativeContact): WhatsappContact {
  const { account_id, ...rest } = row;
  return { ...rest, whatsapp_account_id: account_id };
}

function template(row: NativeTemplate): WhatsappTemplate {
  const { account_id, ...rest } = row;
  return { ...rest, whatsapp_account_id: account_id };
}

/** The native WhatsApp numbers of a tenant in the outreach pages' account shape. */
export async function listWhatsappOutreachAccounts(
  tenantId: string,
): Promise<WhatsappAccount[]> {
  const result = await metaFetch<{ items: NativeAccount[] }>(
    path(tenantId, "accounts"),
  );
  return (result?.items ?? []).map((row) => ({
    id: row.id,
    phone_number_id: row.phone_number_id,
    display_phone_number: row.display_phone_number,
    whatsapp_business_account_id: row.whatsapp_business_account_id,
    status: row.status,
    opt_in_keywords: row.opt_in_keywords,
  }));
}

// --- Contacts and consent -----------------------------------------------------------------

export async function listWhatsappContacts(
  tenantId: string,
  filter: WhatsappContactFilter = {},
): Promise<{ items: WhatsappContact[]; next_cursor: string | null }> {
  const params = new URLSearchParams();
  if (filter.accountId) params.set("account_id", filter.accountId);
  if (filter.consent) params.set("consent", filter.consent);
  if (filter.search) params.set("search", filter.search);
  if (filter.cursor) params.set("cursor", filter.cursor);
  if (filter.limit) params.set("limit", String(filter.limit));
  const query = params.toString();
  const result = await metaFetch<{
    items: NativeContact[];
    next_cursor: string | null;
  }>(path(tenantId, `contacts${query ? `?${query}` : ""}`));
  return {
    items: (result?.items ?? []).map(contact),
    next_cursor: result?.next_cursor ?? null,
  };
}

export async function getWhatsappContact(
  tenantId: string,
  contactId: string,
): Promise<WhatsappContactDetail> {
  const row = await metaFetch<NativeContactDetail>(
    path(tenantId, `contacts/${id(contactId)}`),
  );
  return { ...contact(row), consent_history: row.consent_history };
}

export async function changeWhatsappConsent(
  tenantId: string,
  contactId: string,
  action: "grant" | "revoke",
  proof: string,
): Promise<WhatsappContact> {
  const row = await metaFetch<NativeContact>(
    path(tenantId, `contacts/${id(contactId)}/${action}`),
    { method: "POST", body: { proof } },
  );
  return contact(row);
}

/** Attested CSV import (multipart; the CSRF header is added like every write). */
export async function importWhatsappContacts(
  tenantId: string,
  accountId: string,
  attestation: string,
  file: File,
): Promise<WhatsappImportResult> {
  const form = new FormData();
  form.set("account_id", accountId);
  form.set("attestation", attestation);
  form.set("file", file);
  let response: Response;
  try {
    response = await fetch(`/api/v1/${path(tenantId, "contacts/import")}`, {
      method: "POST",
      headers: csrfHeader(),
      credentials: "same-origin",
      body: form,
    });
  } catch (caught) {
    throw new MetaError(
      "unavailable",
      "NETWORK_ERROR",
      0,
      caught instanceof Error ? caught.message : "Network request failed.",
    );
  }
  rememberCsrfFrom(response.headers);
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const error = (payload as { error?: { code?: string; message?: string } })
      ?.error;
    const failure =
      response.status === 401
        ? "session"
        : response.status === 403
          ? "forbidden"
          : response.status === 404
            ? "not_available"
            : response.status >= 502
              ? "unavailable"
              : "error";
    throw new MetaError(
      failure,
      error?.code ?? "IMPORT_FAILED",
      response.status,
      error?.message ?? "The import failed.",
    );
  }
  return payload as WhatsappImportResult;
}

// --- Templates ----------------------------------------------------------------------------

export async function listWhatsappTemplates(
  tenantId: string,
  accountId: string,
): Promise<WhatsappTemplate[]> {
  const result = await metaFetch<{ items: NativeTemplate[] }>(
    path(tenantId, `templates?account_id=${id(accountId)}`),
  );
  return (result?.items ?? []).map(template);
}

export async function createWhatsappTemplate(
  tenantId: string,
  accountId: string,
  input: WhatsappTemplateInput,
): Promise<WhatsappTemplate> {
  return template(
    await metaFetch<NativeTemplate>(path(tenantId, "templates"), {
      method: "POST",
      body: { account_id: accountId, ...input },
    }),
  );
}

export async function updateWhatsappTemplate(
  tenantId: string,
  templateId: string,
  input: Partial<WhatsappTemplateInput>,
): Promise<WhatsappTemplate> {
  return template(
    await metaFetch<NativeTemplate>(
      path(tenantId, `templates/${id(templateId)}`),
      {
        method: "PATCH",
        body: input,
      },
    ),
  );
}

export async function submitWhatsappTemplate(
  tenantId: string,
  templateId: string,
): Promise<WhatsappTemplate> {
  return template(
    await metaFetch<NativeTemplate>(
      path(tenantId, `templates/${id(templateId)}/submit`),
      { method: "POST" },
    ),
  );
}

export function deleteWhatsappTemplate(
  tenantId: string,
  templateId: string,
): Promise<{ status: "deleted"; id: string }> {
  return metaFetch(path(tenantId, `templates/${id(templateId)}`), {
    method: "DELETE",
  });
}

export function syncWhatsappTemplates(
  tenantId: string,
  accountId: string,
): Promise<{ created: number; updated: number }> {
  return metaFetch(path(tenantId, `accounts/${id(accountId)}/templates/sync`), {
    method: "POST",
  });
}

export function previewWhatsappTemplate(
  tenantId: string,
  templateId: string,
  variables: TemplateVariables,
): Promise<{ components: Record<string, unknown>[] }> {
  return metaFetch(path(tenantId, `templates/${id(templateId)}/preview`), {
    method: "POST",
    body: { variables },
  });
}

/** One test message to a contact with a manual, proven grant (capped per day). */
export function testSendWhatsappTemplate(
  tenantId: string,
  templateId: string,
  contactId: string,
  variables: TemplateVariables,
): Promise<WhatsappTestSendResult> {
  return metaFetch(path(tenantId, `templates/${id(templateId)}/test-send`), {
    method: "POST",
    body: { contact_id: contactId, variables },
  });
}

// --- QR codes and the opt-in link ---------------------------------------------------------

function qrPath(tenantId: string, accountId: string, rest = ""): string {
  return path(tenantId, `accounts/${id(accountId)}/qr-codes${rest}`);
}

export async function listWhatsappQrCodes(
  tenantId: string,
  accountId: string,
): Promise<WhatsappQrCode[]> {
  const result = await metaFetch<{ items: WhatsappQrCode[] }>(
    qrPath(tenantId, accountId),
  );
  return result?.items ?? [];
}

export function createWhatsappQrCode(
  tenantId: string,
  accountId: string,
  input: { label: string; tag: string | null; keyword?: string | null },
): Promise<WhatsappQrCode> {
  return metaFetch(qrPath(tenantId, accountId), {
    method: "POST",
    body: input,
  });
}

/** A Meta-hosted image link (never image bytes). */
export function whatsappQrImage(
  tenantId: string,
  accountId: string,
  qrId: string,
  format: "SVG" | "PNG",
): Promise<{ format: string; qr_image_url: string }> {
  return metaFetch(
    qrPath(tenantId, accountId, `/${id(qrId)}/image?format=${format}`),
  );
}

export function deleteWhatsappQrCode(
  tenantId: string,
  accountId: string,
  qrId: string,
): Promise<{ status: "deleted"; id: string }> {
  return metaFetch(qrPath(tenantId, accountId, `/${id(qrId)}`), {
    method: "DELETE",
  });
}

/** A signed public opt-in link; `rotate` revokes every older link of the number. */
export function createWhatsappOptInLink(
  tenantId: string,
  accountId: string,
  rotate = false,
): Promise<WhatsappOptInLink> {
  return metaFetch(path(tenantId, `accounts/${id(accountId)}/opt-in-link`), {
    method: "POST",
    body: { rotate },
  });
}

// --- Public opt-in (no login) -------------------------------------------------------------

/** Business Mind opt-in links carry `wa1.` tokens; Many's older links carry a JWT. */
export function isNativeOptInToken(token: string): boolean {
  return token.startsWith("wa1.");
}

/**
 * Record a number for the public opt-in link. Throws `ApiError` with the HTTP status
 * (404: link not valid any more, 409: disabled, 422: bad number, 429: too many requests).
 */
export async function submitPublicWhatsappOptIn(
  token: string,
  phone: string,
): Promise<WhatsappPublicOptInResult> {
  const response = await fetch(
    `/api/meta/whatsapp/opt-in/${encodeURIComponent(token)}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "omit",
      body: JSON.stringify({ phone }),
    },
  );
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const error = (payload as { error?: { code?: string; message?: string } })
      ?.error;
    throw new ApiError(
      error?.code ?? "OPT_IN_FAILED",
      response.status,
      error?.message ?? "The request could not be completed.",
    );
  }
  return payload as WhatsappPublicOptInResult;
}
