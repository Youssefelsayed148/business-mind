/** Shapes of the Facebook and WhatsApp account answers from Many (ported from the old dashboard). */

export type BusinessVertical =
  "general" | "restaurant" | "real_estate" | "clinical";

export interface AiSettingsFields {
  business_vertical?: BusinessVertical | string;
  ai_enabled?: boolean;
  ai_cold_dm_enabled?: boolean;
  ai_business_profile?: string | null;
  ai_tone_instructions?: string | null;
  ai_daily_message_cap?: number;
  ai_messages_sent_today?: number;
}

export interface WhatsappAccount extends AiSettingsFields {
  id: string | number;
  phone_number_id: string;
  display_phone_number?: string | null;
  status?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface FacebookPage extends AiSettingsFields {
  id: string | number;
  page_id: string;
  page_name?: string | null;
  status?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface AiSettingsPayload {
  business_vertical: string;
  ai_enabled: boolean;
  ai_cold_dm_enabled?: boolean;
  ai_business_profile: string;
  ai_tone_instructions: string;
  ai_daily_message_cap: number;
}

export interface SaasDelegationConfig {
  saas_delegation_enabled: boolean;
  saas_connection_id: string | null;
  saas_base_url: string | null;
  secret_set: boolean;
  previous_secret_active: boolean;
  previous_secret_expires_at: string | null;
  last_forward_status: string | null;
  last_forward_at: string | null;
  queue_depth: number | null;
  failed_events: number | null;
  retryable_failed_events: number | null;
  degraded: boolean;
}

export type SaasDelegationRetryResult = SaasDelegationConfig & {
  requeued: number;
};

/** A plain date and time, or a fallback; never "Invalid Date". */
export function formatWhen(value: string | null | undefined): string {
  if (!value) return "Not available";
  const time = new Date(value);
  return Number.isNaN(time.getTime()) ? "Not available" : time.toLocaleString();
}

/** One account in the unified Meta channels answer (`org-channels/accounts`), any platform. */
export type OrgChannelHealth =
  "healthy" | "needs_reconnect" | "disconnected" | "erasing";

export interface OrgChannelAccount {
  id: string;
  platform: "instagram" | "facebook" | "whatsapp";
  name: string | null;
  status: string | null;
  health: OrgChannelHealth;
  ai: {
    enabled: boolean;
    cold_dm_enabled: boolean;
    daily_message_cap: number | null;
    messages_sent_today: number | null;
    handoff_after_turns: number | null;
  };
  token_expires_at: string | null;
  updated_at: string | null;
}

/** One row of the unified Automations list (`org-channels/automations`). */
export interface OrgAutomation {
  id: string;
  platform: "instagram" | "facebook" | "whatsapp";
  kind: "comment_to_dm" | "outreach";
  name: string;
  account_id: string | null;
  account_name: string | null;
  status: string;
  enabled: boolean;
  triggers: number;
  sent: number;
  failed: number;
  updated_at: string | null;
}

/** Two comment-to-DM automations whose keywords and target post overlap (`.../conflicts`). */
export interface AutomationConflict {
  platform: "instagram" | "facebook";
  account_id: string;
  keywords: string[];
  live: boolean;
  automations: { id: string; name: string; status: string }[];
}

export interface AutomationLogEntry {
  id: string;
  action: string;
  created_at: string;
  details: Record<string, unknown> | null;
}
