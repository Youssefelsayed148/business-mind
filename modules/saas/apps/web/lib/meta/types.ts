/**
 * Types for the native Business Mind Meta endpoints (Phase D, docs/PHASE-D-PLAN.md section 2).
 * Routes live under `/api/v1/tenants/{tenantId}/meta/...` (client) and
 * `/api/v1/platform/meta/...` (staff). The lanes add business types here as routes land.
 */

export type MetaPlatform = "whatsapp" | "facebook" | "instagram";

export const META_PLATFORMS: readonly MetaPlatform[] = [
  "whatsapp",
  "facebook",
  "instagram",
];

/** Connection health of one channel account. */
export type MetaAccountStatus = "connected" | "needs_reauth" | "disconnected";

/** One connected WhatsApp number, Facebook Page or Instagram account of a tenant. */
export interface MetaAccount {
  id: string;
  platform: MetaPlatform;
  /** Meta's own id (phone number id, Page id, Instagram user id). */
  external_id: string;
  display_name: string;
  status: MetaAccountStatus;
  /** Per-account settings (AI on/off, caps, ...); the shape belongs to each platform lane. */
  settings: Record<string, unknown>;
}

/** One connected Facebook Page (D3a, `GET /tenants/{t}/meta/facebook/pages`). */
export interface FacebookPage {
  /** Business Mind account id (use it in the page routes). */
  id: string;
  connection_id: string;
  bot_id: string;
  /** Meta's Page id. */
  page_id: string;
  page_name: string;
  status: MetaAccountStatus;
  connection_status: "active" | "paused" | "revoked";
  health_status: string;
  ai_enabled: boolean;
  created_at: string;
  updated_at: string;
}

/** Answer of the Facebook connect callback: Pages connected, Pages owned elsewhere. */
export interface FacebookConnectResult {
  connected: FacebookPage[];
  conflicts: { page_id: string; page_name: string | null }[];
}

/** Delivery state of one outbound message, as Meta reports it. */
export type MetaDeliveryStatus =
  | "queued"
  | "sent"
  | "delivered"
  | "read"
  | "failed";

/**
 * Why a Meta call failed, as a page state:
 * forbidden (403), not_available (404: flag off or no such route), session (401),
 * unavailable (network failure or 5xx), error (anything else).
 */
export type MetaFailure =
  | "forbidden"
  | "not_available"
  | "session"
  | "unavailable"
  | "error";
