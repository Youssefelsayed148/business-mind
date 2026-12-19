/** Access tokens for AI assistants, and each organization's AI access switch. */

import { api } from "./api";

/** Window event: the server has just revoked this person's tokens. */
export const CREDENTIALS_CHANGED = "bm:credentials-changed";

export type AccessLevel = "read" | "write" | "owner";

export const ACCESS_LEVELS: { value: AccessLevel; label: string }[] = [
  { value: "read", label: "Read only" },
  { value: "write", label: "Write only" },
  { value: "owner", label: "Read and write" },
];

export type Area = "bots" | "channels" | "campaigns" | "inbox" | "team";

export const AREAS: { value: Area; label: string }[] = [
  { value: "bots", label: "Bots and knowledge" },
  { value: "channels", label: "Channels and automations" },
  { value: "campaigns", label: "WhatsApp campaigns and templates" },
  { value: "inbox", label: "Inbox and contacts (customer data)" },
  { value: "team", label: "Team and organization" },
];

/** A read-only connection changes nothing, so only the inbox area means anything to it. */
export const areasFor = (level: AccessLevel) =>
  level === "read" ? AREAS.filter((area) => area.value === "inbox") : AREAS;

export interface AccessToken {
  id: string;
  name: string;
  prefix: string;
  access_level: AccessLevel;
  areas: Area[];
  tenant_ids: string[];
  expires_at: string;
  created_at: string;
  last_used_at: string | null;
}

export const listTokens = () => api<AccessToken[]>("account/tokens");
export const createToken = (body: {
  name: string;
  access_level: AccessLevel;
  tenant_ids: string[];
  areas: Area[];
  expires_days: number;
}) =>
  api<AccessToken & { token: string }>("account/tokens", {
    method: "POST",
    body,
  });
export const revokeToken = (id: string) =>
  api<void>(`account/tokens/${id}`, { method: "DELETE" });
export const getAiAccess = (tenantId: string) =>
  api<{ blocked: boolean; blocked_areas: Area[] }>(
    `tenants/${tenantId}/mcp-access`,
  );
export const setAiAccess = (
  tenantId: string,
  blocked: boolean,
  blockedAreas?: Area[],
) =>
  api<{ blocked: boolean }>(`tenants/${tenantId}/mcp-access`, {
    method: "PUT",
    body: { blocked, ...(blockedAreas && { blocked_areas: blockedAreas }) },
  });

export interface PendingAction {
  id: string;
  tool: string;
  description: string;
  arguments: Record<string, unknown>;
  status: string;
  result_code: string | null;
  connection: string;
  requested_by: string;
  created_at: string;
  expires_at: string;
}

export interface Activity {
  at: string;
  who: string | null;
  connection: string | null;
  tool: string;
  result: string;
}

export const listActions = (tenantId: string) =>
  api<PendingAction[]>(`tenants/${tenantId}/mcp-actions`);
export const decideAction = (
  tenantId: string,
  id: string,
  decision: "approve" | "reject",
) =>
  api<{
    status: string;
    result_code: string | null;
    result?: { status?: string; link_path?: string } | null;
  }>(`tenants/${tenantId}/mcp-actions/${id}/${decision}`, { method: "POST" });
export const listActivity = (tenantId: string) =>
  api<Activity[]>(`tenants/${tenantId}/mcp-activity`);
