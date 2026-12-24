/**
 * Client for the v2 agent staff API at /api/v1/agent/{tenant} (apps/api app/agent/router.py,
 * tickets/router.py, store_router.py). Flag off, or no permission, answers 404 for everything.
 * Writes carry the CSRF header through `api()`.
 */
import { api, ApiError } from "./api";
import type { Autonomy, CatalogTool, TurnStep } from "./agent-ui";

export interface AgentSettings {
  enabled: boolean;
  autonomy: Autonomy;
  tools: string[];
  limits: Record<string, number>;
  catalog: CatalogTool[];
  limit_keys: string[];
}

export interface AgentSettingsBody {
  enabled: boolean;
  autonomy: Autonomy;
  tools: string[];
  limits: Record<string, number>;
}

export interface AgentStore {
  connected?: boolean;
  kind?: "shopify" | "custom" | null;
  endpoint?: string | null;
  api_version?: string | null;
  status?: string | null;
  last_error_code?: string | null;
  updated_at?: string | null;
}

export interface AgentStoreBody {
  kind: "shopify" | "custom";
  endpoint: string;
  credential: string;
  api_version?: string;
}

export interface AgentAction {
  id: string;
  conversation_id: string;
  tool: string;
  summary: string;
  status: string;
  result_code: string | null;
  confirmed_via: string | null;
  created_at: string;
  updated_at: string;
}

export interface AgentTurn {
  id: string;
  mode: string;
  outcome: string;
  handover_reason: string | null;
  handover_summary?: string | null;
  reply: string | null;
  steps: TurnStep[];
  model_calls: number;
  visitor_message_id: string | null;
  created_at: string;
}

export interface Ticket {
  id: string;
  number: number;
  contact_id: string | null;
  conversation_id: string | null;
  category: string;
  status: string;
  priority: string;
  subject: string;
  summary: string;
  order_ref_external: string | null;
  source: string;
  assigned_user_id: string | null;
  created_at: string | null;
  updated_at: string | null;
  resolved_at: string | null;
}

export interface TicketNote {
  id: string;
  author_type: string;
  author_user_id: string | null;
  text: string;
  created_at: string | null;
}

export interface RefundLine {
  title?: string;
  quantity?: number;
  unit_price?: string;
}

export interface RefundRequest {
  id: string;
  ticket_id: string;
  ticket_number: number | null;
  contact_id: string | null;
  conversation_id: string | null;
  order_external_id: string;
  order_number: string;
  currency: string;
  order_total: string;
  requested_lines: RefundLine[];
  reason: string;
  customer_note: string;
  status: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  created_at: string | null;
}

export interface TicketDetail extends Ticket {
  notes: TicketNote[];
  refund_request: RefundRequest | null;
}

export interface Page<T> {
  items: T[];
  next_offset: number | null;
}

const base = (tenantId: string) => `agent/${encodeURIComponent(tenantId)}`;
const qs = (params: Record<string, string | number | undefined | null>) => {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params))
    if (value !== undefined && value !== null && value !== "")
      search.set(key, String(value));
  const text = search.toString();
  return text ? `?${text}` : "";
};
const id = (value: string) => encodeURIComponent(value);

/** True for the answer the agent API gives when the feature or the permission is missing. */
export function isNotAvailable(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

export const getAgentSettings = (tenantId: string) =>
  api<AgentSettings>(`${base(tenantId)}/settings`);
export const putAgentSettings = (tenantId: string, body: AgentSettingsBody) =>
  api<AgentSettings>(`${base(tenantId)}/settings`, { method: "PUT", body });

export const getAgentStore = (tenantId: string) =>
  api<AgentStore>(`${base(tenantId)}/store`);
export const putAgentStore = (tenantId: string, body: AgentStoreBody) =>
  api<AgentStore>(`${base(tenantId)}/store`, { method: "PUT", body });
export const deleteAgentStore = (tenantId: string) =>
  api<AgentStore>(`${base(tenantId)}/store`, { method: "DELETE" });
export const testAgentStore = (tenantId: string) =>
  api<{ ok: boolean; code: string | null }>(`${base(tenantId)}/store/test`, {
    method: "POST",
    body: {},
  });

export const listAgentActions = (tenantId: string, status?: string) =>
  api<{ items: AgentAction[] }>(`${base(tenantId)}/actions${qs({ status })}`);
export const decideAgentAction = (
  tenantId: string,
  actionId: string,
  decision: "approve" | "reject",
) =>
  api<{ id: string; status: string; result_code: string | null }>(
    `${base(tenantId)}/actions/${id(actionId)}/${decision}`,
    { method: "POST", body: {} },
  );

export const conversationTurns = (tenantId: string, conversationId: string) =>
  api<{ items: AgentTurn[] }>(
    `${base(tenantId)}/conversations/${id(conversationId)}/turns`,
  );

export const listTickets = (
  tenantId: string,
  params: { status?: string; offset?: number } = {},
) =>
  api<Page<Ticket>>(
    `${base(tenantId)}/tickets${qs({ status: params.status, offset: params.offset })}`,
  );
export const getTicket = (tenantId: string, ticketId: string) =>
  api<TicketDetail>(`${base(tenantId)}/tickets/${id(ticketId)}`);
export const patchTicket = (
  tenantId: string,
  ticketId: string,
  body: { status?: string; priority?: string },
) =>
  api<Ticket>(`${base(tenantId)}/tickets/${id(ticketId)}`, {
    method: "PATCH",
    body,
  });
export const addTicketNote = (
  tenantId: string,
  ticketId: string,
  text: string,
) =>
  api<TicketNote>(`${base(tenantId)}/tickets/${id(ticketId)}/notes`, {
    method: "POST",
    body: { text },
  });

export const listRefundRequests = (
  tenantId: string,
  params: { status?: string; offset?: number } = {},
) =>
  api<Page<RefundRequest>>(
    `${base(tenantId)}/refund-requests${qs({ status: params.status, offset: params.offset })}`,
  );
export const decideRefundRequest = (
  tenantId: string,
  requestId: string,
  decision: "approve" | "reject",
  note?: string,
) =>
  api<RefundRequest>(
    `${base(tenantId)}/refund-requests/${id(requestId)}/decision`,
    {
      method: "POST",
      body:
        note && note.trim() ? { decision, note: note.trim() } : { decision },
    },
  );
