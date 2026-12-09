/**
 * Native WhatsApp campaigns and outreach health (Phase D, D2c). Routes under
 * `/api/v1/tenants/{tenantId}/meta/whatsapp/{campaigns,health,outreach-settings}`.
 * Every call goes through `metaFetch`, so CSRF, sign-out on 401 and typed failures are shared.
 */
import { metaFetch, tenantMetaPath } from "./client";

export type WaCampaignStatus =
  | "draft"
  | "scheduled"
  | "running"
  | "paused"
  | "completed"
  | "cancelled"
  | "failed";

export type WaTemplateStatus =
  | "unknown"
  | "pending"
  | "approved"
  | "rejected"
  | "paused"
  | "disabled"
  | "missing";

/** One template variable: a fixed text, or the contact's name with a fallback. */
export type WaVariableSpec =
  | { source: "literal"; value: string }
  | { source: "contact.display_name"; fallback: string };

export interface WaCampaign {
  id: string;
  account_id: string;
  name: string;
  status: WaCampaignStatus;
  template_name: string;
  template_language: string;
  template_category: string | null;
  template_status: WaTemplateStatus;
  template_synced_at: string | null;
  variable_mapping: Record<string, WaVariableSpec>;
  throttle_per_minute: number;
  scheduled_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  /** operator, circuit_breaker or account_health. */
  paused_reason: string | null;
  total_recipients: number;
  sent_count: number;
  delivered_count: number;
  read_count: number;
  failed_count: number;
  skipped_count: number;
  created_at: string;
  updated_at: string;
}

export interface WaCampaignCreate {
  account_id: string;
  name: string;
  template_name: string;
  template_language: string;
  scheduled_at?: string | null;
  throttle_per_minute?: number;
  variable_mapping?: Record<string, WaVariableSpec>;
}

export interface WaReasonCount {
  count: number;
  reasons: Record<string, number>;
}

export interface WaDryRun {
  eligible: number;
  terminal_skips: WaReasonCount;
  deferrable_blocks: WaReasonCount;
  estimated_days_to_finish: number;
  daily_cap: number;
  used_in_rolling_24h: number;
}

export interface WaCampaignStats {
  campaign: WaCampaign;
  recipient_statuses: Record<string, number>;
  reasons: Record<string, number>;
  row_count: number;
}

export interface WaHealth {
  account_id: string;
  display_name: string;
  phone_number_id: string;
  account_status: string;
  /** The first reason a campaign may not start or resume now; null when healthy. */
  blocked_reason: string | null;
  quality_rating: string | null;
  messaging_limit_tier: string | null;
  outreach_paused: boolean;
  outreach_paused_reason: string | null;
  outreach_paused_at: string | null;
  health_checked_at: string | null;
  health_age_seconds: number | null;
  sent_recipient_count_24h: number;
  daily_cap: number;
  ctwa_counts_as_consent: boolean;
  transactional_utility_attested: boolean;
}

export interface WaOutreachSettings {
  ctwa_counts_as_consent?: boolean;
  transactional_utility_attested?: boolean;
  outreach_daily_cap?: number;
}

function path(tenantId: string, rest: string): string {
  return tenantMetaPath(tenantId, `whatsapp/${rest}`);
}

function campaignPath(tenantId: string, id: string, rest = ""): string {
  return path(tenantId, `campaigns/${encodeURIComponent(id)}${rest}`);
}

export async function listWaCampaigns(
  tenantId: string,
  accountId?: string,
): Promise<WaCampaign[]> {
  const query = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  const result = await metaFetch<{ items: WaCampaign[] }>(
    path(tenantId, `campaigns${query}`),
  );
  return result?.items ?? [];
}

export function createWaCampaign(
  tenantId: string,
  body: WaCampaignCreate,
): Promise<WaCampaign> {
  return metaFetch<WaCampaign>(path(tenantId, "campaigns"), {
    method: "POST",
    body,
  });
}

export function getWaCampaignStats(
  tenantId: string,
  id: string,
): Promise<WaCampaignStats> {
  return metaFetch<WaCampaignStats>(campaignPath(tenantId, id, "/stats"));
}

export function dryRunWaCampaign(
  tenantId: string,
  id: string,
): Promise<WaDryRun> {
  return metaFetch<WaDryRun>(campaignPath(tenantId, id, "/dry-run"), {
    method: "POST",
    body: {},
  });
}

export type WaCampaignAction = "start" | "pause" | "resume" | "cancel";

/** Start (queued, 202), pause, resume (needs an audited note) or cancel a campaign. */
export function changeWaCampaign(
  tenantId: string,
  id: string,
  action: WaCampaignAction,
  note?: string,
): Promise<WaCampaign> {
  return metaFetch<WaCampaign>(campaignPath(tenantId, id, `/${action}`), {
    method: "POST",
    body: action === "resume" ? { note: note ?? "" } : undefined,
  });
}

export async function listWaHealth(tenantId: string): Promise<WaHealth[]> {
  const result = await metaFetch<{ items: WaHealth[] }>(
    path(tenantId, "health"),
  );
  return result?.items ?? [];
}

export function refreshWaHealth(
  tenantId: string,
  accountId: string,
): Promise<{ accepted: boolean; account_id: string }> {
  return metaFetch(
    path(tenantId, `health/${encodeURIComponent(accountId)}/refresh`),
    { method: "POST" },
  );
}

export function updateWaOutreachSettings(
  tenantId: string,
  accountId: string,
  body: WaOutreachSettings,
): Promise<WaHealth> {
  return metaFetch<WaHealth>(
    path(tenantId, `outreach-settings/${encodeURIComponent(accountId)}`),
    { method: "PATCH", body },
  );
}

/** Campaign states that no longer change (the detail page stops polling). */
export function waCampaignIsFinal(status: string): boolean {
  return ["completed", "cancelled", "failed"].includes(status);
}

/** Placeholder numbers (`{{1}}`) of a mapping, ascending. */
export function waMappingIndexes(
  mapping: Record<string, WaVariableSpec>,
): number[] {
  return Object.keys(mapping)
    .map(Number)
    .filter((value) => Number.isInteger(value) && value > 0)
    .sort((a, b) => a - b);
}
