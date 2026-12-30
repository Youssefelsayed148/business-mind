/**
 * The away message: one rule per organization, sent when a customer writes outside
 * working hours. API: `/api/v1/tenants/{tenantId}/away-message`.
 */
import { api } from "./api";

export type AwayChannel = "whatsapp" | "messenger";
export type AwayBotBehaviour = "answer" | "quiet";

export interface AwayMessageInput {
  enabled: boolean;
  timezone: string;
  /** 0 is Monday, 6 is Sunday. */
  days: number[];
  start_time: string;
  end_time: string;
  message_en: string;
  message_ar: string;
  channels: AwayChannel[];
  bot_outside_hours: AwayBotBehaviour;
}

export interface AwayMessage extends AwayMessageInput {
  configured: boolean;
  sent_count: number;
  connected_channels: AwayChannel[];
}

export const AWAY_CHANNEL_LABEL: Record<AwayChannel, string> = {
  whatsapp: "WhatsApp",
  messenger: "Messenger",
};

/** Sunday first, as the working week starts here. */
export const AWAY_DAYS: { value: number; label: string }[] = [
  { value: 6, label: "Sun" },
  { value: 0, label: "Mon" },
  { value: 1, label: "Tue" },
  { value: 2, label: "Wed" },
  { value: 3, label: "Thu" },
  { value: 4, label: "Fri" },
  { value: 5, label: "Sat" },
];

const path = (tenantId: string) =>
  `tenants/${encodeURIComponent(tenantId)}/away-message`;

export function getAwayMessage(tenantId: string): Promise<AwayMessage> {
  return api<AwayMessage>(path(tenantId));
}

export function saveAwayMessage(
  tenantId: string,
  input: AwayMessageInput,
): Promise<AwayMessage> {
  return api<AwayMessage>(path(tenantId), { method: "PUT", body: input });
}

/** The fields the API accepts, without the read-only ones it returns. */
export function awayInput(rule: AwayMessage): AwayMessageInput {
  return {
    enabled: rule.enabled,
    timezone: rule.timezone,
    days: rule.days,
    start_time: rule.start_time,
    end_time: rule.end_time,
    message_en: rule.message_en,
    message_ar: rule.message_ar,
    channels: rule.channels,
    bot_outside_hours: rule.bot_outside_hours,
  };
}

/** "Sun, Mon, Tue · 09:00 to 17:00 (Africa/Cairo)". */
export function awayHours(rule: AwayMessageInput): string {
  const days = AWAY_DAYS.filter((day) => rule.days.includes(day.value))
    .map((day) => day.label)
    .join(", ");
  return `${days} · ${rule.start_time} to ${rule.end_time} (${rule.timezone})`;
}
