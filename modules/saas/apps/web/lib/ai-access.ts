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

export interface AccessToken {
  id: string;
  name: string;
  prefix: string;
  access_level: AccessLevel;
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
  expires_days: number;
}) =>
  api<AccessToken & { token: string }>("account/tokens", {
    method: "POST",
    body,
  });
export const revokeToken = (id: string) =>
  api<void>(`account/tokens/${id}`, { method: "DELETE" });
export const getAiAccess = (tenantId: string) =>
  api<{ blocked: boolean }>(`tenants/${tenantId}/mcp-access`);
export const setAiAccess = (tenantId: string, blocked: boolean) =>
  api<{ blocked: boolean }>(`tenants/${tenantId}/mcp-access`, {
    method: "PUT",
    body: { blocked },
  });
