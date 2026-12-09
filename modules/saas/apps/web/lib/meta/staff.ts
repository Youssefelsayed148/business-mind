/**
 * D4b: the client activity card and the /platform staff pages on native data.
 *
 * Client: `GET /api/v1/tenants/{t}/meta/overview`.
 * Staff:  `GET /api/v1/platform/meta/{overview,leads,leads/export.csv,messages,logs}` and
 *         `POST /api/v1/platform/meta/messages/{id}/retry` (staff only; 404 while the flag is off).
 */
import { metaFetch, platformMetaPath, tenantMetaPath } from "./client";

export type MetaChannel = "whatsapp" | "messenger" | "instagram";

export const META_CHANNELS: readonly MetaChannel[] = [
  "whatsapp",
  "messenger",
  "instagram",
];

export const META_CHANNEL_LABEL: Record<MetaChannel, string> = {
  whatsapp: "WhatsApp",
  messenger: "Messenger",
  instagram: "Instagram",
};

export interface MetaChannelActivity {
  channel: MetaChannel;
  messages_in: number;
  messages_out: number;
  failed_sends: number;
}

/** The Overview activity card of one organization (native data, the caller's locations). */
export interface MetaOverview {
  window_days: number;
  since: string;
  totals: {
    messages_in: number;
    messages_out: number;
    failed_sends: number;
    active_conversations: number;
    new_leads: number;
  };
  channels: MetaChannelActivity[];
  accounts: {
    connected: number;
    needs_reauth: number;
    by_platform: Record<"whatsapp" | "facebook" | "instagram", number>;
  };
}

export function getMetaOverview(
  tenantId: string,
  days = 7,
): Promise<MetaOverview> {
  return metaFetch<MetaOverview>(
    tenantMetaPath(tenantId, `overview?days=${days}`),
  );
}

export interface StaffOrganizationRef {
  id: string;
  name: string;
}

export interface StaffChannelsOverview {
  window_days: number;
  since: string;
  totals: {
    organizations: number;
    native_connections: number;
    accounts_connected: number;
    accounts_needs_reauth: number;
    messages_in: number;
    messages_out: number;
    failed_sends: number;
    active_conversations: number;
    new_leads: number;
    webhook_failures: number;
  };
  channels: MetaChannelActivity[];
  organizations: {
    organization: StaffOrganizationRef;
    accounts: number;
    messages_in: number;
    messages_out: number;
    failed_sends: number;
    new_leads: number;
  }[];
}

export interface StaffLead {
  contact_id: string;
  organization: StaffOrganizationRef;
  display_name: string | null;
  email: string | null;
  phone: string | null;
  source_channel: string | null;
  identities: {
    channel: MetaChannel;
    external_id: string;
    account_name: string | null;
    first_seen: string;
  }[];
  created_at: string;
  updated_at: string;
}

export interface StaffMessage {
  id: string;
  organization: StaffOrganizationRef;
  conversation_id: string;
  channel: MetaChannel;
  account_name: string | null;
  sender_type: "ai" | "agent";
  delivery_status: string | null;
  error_code: string | null;
  provider_message_id: string | null;
  connection_status: string;
  retryable: boolean;
  created_at: string;
  accepted_at: string | null;
}

export type StaffLogLevel = "info" | "warning" | "error";
export type StaffLogSource = "audit" | "webhook";

export interface StaffLog {
  id: string;
  source: StaffLogSource;
  level: StaffLogLevel;
  event_type: string;
  message: string;
  organization: StaffOrganizationRef | null;
  actor_email: string | null;
  target_type: string | null;
  target_id: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

function query(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  return search.size ? `?${search.toString()}` : "";
}

export function getStaffChannelsOverview(
  days = 1,
): Promise<StaffChannelsOverview> {
  return metaFetch(platformMetaPath(`overview${query({ days })}`));
}

export interface StaffLeadFilters {
  tenant_id?: string;
  channel?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export function listStaffLeads(
  filters: StaffLeadFilters = {},
): Promise<{ total: number; leads: StaffLead[] }> {
  return metaFetch(platformMetaPath(`leads${query({ ...filters })}`));
}

/** Same-origin link to one organization's native leads CSV (the browser sends the cookie). */
export function staffLeadsExportUrl(tenantId: string, channel = ""): string {
  return `/api/v1/${platformMetaPath(
    `leads/export.csv${query({ tenant_id: tenantId, channel })}`,
  )}`;
}

export interface StaffMessageFilters {
  tenant_id?: string;
  channel?: string;
  status?: string;
  limit?: number;
  offset?: number;
}

export function listStaffMessages(
  filters: StaffMessageFilters = {},
): Promise<{ total: number; messages: StaffMessage[] }> {
  return metaFetch(platformMetaPath(`messages${query({ ...filters })}`));
}

/** Send a failed native message again (the API re-arms its single send job). */
export function retryStaffMessage(
  message: Pick<StaffMessage, "id" | "organization">,
): Promise<{ message: StaffMessage }> {
  return metaFetch(
    platformMetaPath(`messages/${encodeURIComponent(message.id)}/retry`),
    { method: "POST", body: { tenant_id: message.organization.id } },
  );
}

export interface StaffLogFilters {
  tenant_id?: string;
  level?: string;
  source?: string;
  limit?: number;
}

export function listStaffLogs(
  filters: StaffLogFilters = {},
): Promise<{ logs: StaffLog[] }> {
  return metaFetch(platformMetaPath(`logs${query({ ...filters })}`));
}
