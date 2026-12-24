/**
 * Native comment-to-DM automations (Phase D, D4a): one API for every platform under
 * `/api/v1/tenants/{tenantId}/meta/automations...`. Facebook runs natively now; Instagram
 * (D5b) uses the same routes and shapes. Every call goes through `metaFetch`.
 */
import { metaFetch, tenantMetaPath } from "./client";

export type AutomationPlatform = "facebook" | "instagram";
export type AutomationStatus = "draft" | "active" | "paused";
export type AutomationMatchType = "contains" | "exact" | "starts_with";
export type AutomationTargetScope = "any_post" | "specific_post";

export interface AutomationKeyword {
  id: string;
  keyword: string;
}

export interface Automation {
  id: string;
  platform: AutomationPlatform;
  kind: "comment_to_dm";
  account_id: string;
  account_name: string;
  account_external_id: string;
  account_status: string;
  name: string;
  description: string | null;
  status: AutomationStatus;
  enabled: boolean;
  target_scope: AutomationTargetScope;
  target_post_id: string | null;
  target_post_label: string | null;
  target_post_url: string | null;
  match_type: AutomationMatchType;
  message_template: string;
  link_url: string | null;
  cooldown_hours: number;
  delivery_mode: "instant" | "follow_prompt";
  comment_reply_enabled: boolean;
  comment_reply_text: string | null;
  /** Instagram follow gate (D5b): the card shown before the DM when delivery_mode is follow_prompt. */
  follow_prompt_title?: string | null;
  follow_prompt_description?: string | null;
  follow_prompt_profile_url?: string | null;
  follow_prompt_button_label?: string | null;
  follow_prompt_profile_label?: string | null;
  keywords: AutomationKeyword[];
  stats: { triggers: number; sent: number; failed: number };
  created_at: string;
  updated_at: string;
}

/** Detail adds the received comments of the automation by outcome (sent, cooldown, ...). */
export interface AutomationDetail extends Automation {
  comments: Record<string, number>;
}

export interface AutomationInput {
  name?: string;
  description?: string | null;
  target_scope?: AutomationTargetScope;
  target_post_id?: string | null;
  match_type?: AutomationMatchType;
  message_template?: string;
  link_url?: string | null;
  cooldown_hours?: number;
  /** Chosen post's caption and address (shown on the automation; D5c media picker). */
  target_post_label?: string | null;
  target_post_url?: string | null;
  /** Instagram only (D5b); Facebook accepts instant delivery only. */
  delivery_mode?: "instant" | "follow_prompt";
  comment_reply_enabled?: boolean;
  comment_reply_text?: string | null;
  follow_prompt_title?: string | null;
  follow_prompt_description?: string | null;
  follow_prompt_profile_url?: string | null;
  follow_prompt_button_label?: string | null;
  follow_prompt_profile_label?: string | null;
}

export interface AutomationCreateInput extends AutomationInput {
  account_id: string;
  name: string;
  keywords?: string[];
}

export interface AutomationSimulation {
  matched: boolean;
  matched_keyword: string | null;
  rendered_message: string | null;
  blocked_by: string[];
}

export interface AutomationLogEntry {
  id: string;
  action: string;
  created_at: string;
  details: Record<string, unknown>;
}

export interface AutomationConflict {
  platform: AutomationPlatform;
  account_id: string;
  keywords: string[];
  live: boolean;
  automations: { id: string; name: string; status: AutomationStatus }[];
}

function path(tenantId: string, rest = ""): string {
  return tenantMetaPath(tenantId, `automations${rest}`);
}

function item(tenantId: string, id: string, rest = ""): string {
  return path(tenantId, `/${encodeURIComponent(id)}${rest}`);
}

export async function listAutomations(
  tenantId: string,
  platform?: AutomationPlatform,
): Promise<Automation[]> {
  const query = platform ? `?platform=${platform}` : "";
  const result = await metaFetch<{ items: Automation[] }>(
    path(tenantId, query),
  );
  return result?.items ?? [];
}

export function getAutomation(
  tenantId: string,
  id: string,
): Promise<AutomationDetail> {
  return metaFetch<AutomationDetail>(item(tenantId, id));
}

export function createAutomation(
  tenantId: string,
  input: AutomationCreateInput,
): Promise<AutomationDetail> {
  return metaFetch<AutomationDetail>(path(tenantId), {
    method: "POST",
    body: input,
  });
}

export function updateAutomation(
  tenantId: string,
  id: string,
  input: AutomationInput,
): Promise<AutomationDetail> {
  return metaFetch<AutomationDetail>(item(tenantId, id), {
    method: "PATCH",
    body: input,
  });
}

export function setAutomationEnabled(
  tenantId: string,
  id: string,
  enabled: boolean,
): Promise<AutomationDetail> {
  return metaFetch<AutomationDetail>(
    item(tenantId, id, enabled ? "/activate" : "/pause"),
    { method: "POST" },
  );
}

export function cloneAutomation(
  tenantId: string,
  id: string,
): Promise<AutomationDetail> {
  return metaFetch<AutomationDetail>(item(tenantId, id, "/clone"), {
    method: "POST",
  });
}

export function deleteAutomation(tenantId: string, id: string): Promise<void> {
  return metaFetch<void>(item(tenantId, id), { method: "DELETE" });
}

export function simulateAutomation(
  tenantId: string,
  id: string,
  input: { comment_text: string; username?: string; post_id?: string },
): Promise<AutomationSimulation> {
  return metaFetch<AutomationSimulation>(item(tenantId, id, "/simulate"), {
    method: "POST",
    body: input,
  });
}

export function addAutomationKeyword(
  tenantId: string,
  id: string,
  keyword: string,
): Promise<AutomationDetail> {
  return metaFetch<AutomationDetail>(item(tenantId, id, "/keywords"), {
    method: "POST",
    body: { keyword },
  });
}

export function removeAutomationKeyword(
  tenantId: string,
  id: string,
  keywordId: string,
): Promise<AutomationDetail> {
  return metaFetch<AutomationDetail>(
    item(tenantId, id, `/keywords/${encodeURIComponent(keywordId)}`),
    { method: "DELETE" },
  );
}

export async function automationLog(
  tenantId: string,
  id: string,
  limit = 50,
): Promise<AutomationLogEntry[]> {
  const result = await metaFetch<{ items: AutomationLogEntry[] }>(
    item(tenantId, id, `/log?limit=${limit}`),
  );
  return result?.items ?? [];
}

export async function automationConflicts(
  tenantId: string,
): Promise<AutomationConflict[]> {
  const result = await metaFetch<{ items: AutomationConflict[] }>(
    path(tenantId, "/conflicts"),
  );
  return result?.items ?? [];
}

/** Plain words for the follow-card steps of the run log; other actions show as they are. */
export const LOG_ACTIONS: Record<string, string> = {
  follow_prompt_queued: "Follow card queued",
  follow_prompt_sent: "Follow card sent",
  follow_prompt_awaiting_tap: "Waiting for the button tap",
  follow_check_postback_received: "Button tapped, checking the follow",
  follow_confirmed_delivering: "Follow confirmed",
  already_following_delivered: "Already a follower: message sent without a card",
  follow_not_confirmed_reprompted: "Not following yet: card sent again",
  follow_check_no_answer_reprompted:
    "Instagram did not say whether they follow: card sent again",
  follow_reprompt_failed: "The card could not be sent again",
  final_delivery_sent: "Message sent",
  final_delivery_failed: "The message could not be sent after the follow",
};

/** Plain words for why a simulated comment would not be answered right now. */
export const SIMULATION_BLOCKERS: Record<string, string> = {
  not_active: "The automation is not on.",
  account_not_connected: "The account is not connected.",
  other_post: "The comment is on another post.",
  invalid_template: "The message cannot be built from its template.",
  no_keyword_match: "No keyword matches this comment.",
};
