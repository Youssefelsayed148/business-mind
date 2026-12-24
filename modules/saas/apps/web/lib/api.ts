/**
 * Typed API client for the FastAPI backend (docs/05 contracts).
 *
 * All requests are relative (same origin) through the Next.js rewrite proxy.
 * Session cookies are sent with credentials: "include"; every write carries
 * the double-submit CSRF header read from the csrf cookie.
 */

export const SESSION_COOKIE = "chatbot_session";
export const CSRF_COOKIE = "chatbot_csrf";

/** Per-field validation detail (docs/05): dotted field path + message. */
export interface FieldError {
  field: string;
  message: string;
}

export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly requestId: string | undefined;
  /** 422 field details, when the API sent them; empty otherwise. */
  readonly fieldErrors: FieldError[];
  /** Extra data some errors carry in `error.details`; undefined otherwise. */
  readonly details: Record<string, unknown> | undefined;

  constructor(
    code: string,
    status: number,
    message: string,
    requestId?: string,
    fieldErrors: FieldError[] = [],
    details?: Record<string, unknown>,
  ) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.requestId = requestId;
    this.fieldErrors = fieldErrors;
    this.details = details;
  }
}

export type Role = "admin" | "editor" | "viewer";

export interface Contact {
  id: string;
  display_name: string;
  email: string | null;
  phone: string | null;
  stage: string;
  tags: string[];
  custom_fields: Record<string, unknown>;
  consent: Record<string, unknown>;
  source_channel: string | null;
  /** P6-05b: distinct identity channels measured for this contact. */
  channels?: string[];
  created_at: string;
  updated_at: string;
}

export interface ContactProfile {
  contact: Contact;
  identities: { channel: string; external_id: string; created_at: string }[];
  timeline: {
    type: string;
    id?: string;
    conversation_id?: string;
    channel?: string;
    status?: string;
    text?: string;
    created_at: string;
  }[];
}

export interface FollowUp {
  id: string;
  conversation_id: string;
  contact_id: string | null;
  send_at: string;
  text: string;
  status: "scheduled" | "ready" | "delivered" | "cancelled";
  created_at: string;
  delivered_at: string | null;
}

export interface HandoffAnalytics {
  total_conversations: number;
  handoff_count: number;
  handoff_rate: number | null;
  average_first_human_reply_seconds: number | null;
  conversations_by_channel: Record<string, number>;
  /** P6-05b per-channel measured breakdown (website + delegated channels). */
  channel_breakdown: ChannelBreakdownRow[];
  /** P6-05b channel conversations grouped by Many campaign name. */
  conversations_by_campaign: Record<string, number>;
  resolved_vs_open: { resolved: number; open: number };
  sentiment_distribution: Record<string, number>;
  agent_workload: Record<string, number>;
  /** Same-length window immediately before `from`..`to` (B3 BE-2). Optional: older mocks omit it. */
  previous?: HandoffAnalyticsPrevious;
}

export interface HandoffAnalyticsPrevious {
  from: string;
  to: string;
  total_conversations: number;
  handoff_count: number;
  handoff_rate: number | null;
  average_first_human_reply_seconds: number | null;
}

/** One UTC day, zero-filled by the API (B3 BE-1). Website and channel conversations. */
export interface ConversationTimeseriesDay {
  day: string;
  conversations: number;
  handoffs: number;
  resolved: number;
  /** Conversations per channel. Optional: older API builds omit it. */
  by_channel?: Record<string, number>;
}
export interface ConversationTimeseries {
  from: string;
  to: string;
  days: ConversationTimeseriesDay[];
}

export interface ChannelBreakdownRow {
  channel: string;
  conversations: number;
  handoff_count: number;
  handoff_rate: number | null;
  unanswered_questions: number;
  median_first_response_seconds: number | null;
  resolved_count: number;
  resolved_rate: number | null;
}

const CONTACTS = (tenantId: string) => `tenants/${tenantId}/contacts`;

/** Contact list filters: a channel, and where the contact came from. */
export interface ContactFilters {
  channel?: string;
  /** `channel_lead` (WhatsApp, Messenger, Instagram), `website` or `manual`. */
  source?: string;
}

function contactFilterQuery(filters: ContactFilters): URLSearchParams {
  const query = new URLSearchParams();
  if (filters.channel) query.set("channel", filters.channel);
  if (filters.source) query.set("source", filters.source);
  return query;
}

/** Same-origin link to the contacts CSV export with the list's filters. */
export function contactsExportUrl(
  tenantId: string,
  filters: ContactFilters = {},
): string {
  const query = contactFilterQuery(filters);
  const suffix = query.size ? `?${query.toString()}` : "";
  return `/api/v1/tenants/${tenantId}/contacts/export.csv${suffix}`;
}

export async function listContacts(
  tenantId: string,
  filters: ContactFilters = {},
): Promise<Contact[]> {
  const query = contactFilterQuery(filters);
  const suffix = query.size ? `?${query.toString()}` : "";
  const result = await api<{ contacts: Contact[] }>(
    `${CONTACTS(tenantId)}${suffix}`,
  );
  return result.contacts;
}

export function getContact(
  tenantId: string,
  contactId: string,
): Promise<ContactProfile> {
  return api<ContactProfile>(`${CONTACTS(tenantId)}/${contactId}`);
}

export function createContact(
  tenantId: string,
  body: Partial<Contact>,
): Promise<Contact> {
  return api<Contact>(CONTACTS(tenantId), { method: "POST", body });
}

export function updateContact(
  tenantId: string,
  contactId: string,
  body: Partial<Contact>,
): Promise<Contact> {
  return api<Contact>(`${CONTACTS(tenantId)}/${contactId}`, {
    method: "PATCH",
    body,
  });
}

export function mergeContact(
  tenantId: string,
  sourceId: string,
  targetId: string,
): Promise<Contact> {
  return api<Contact>(
    `${CONTACTS(tenantId)}/${sourceId}/merge?target_id=${encodeURIComponent(targetId)}`,
    { method: "POST" },
  );
}

export function eraseContact(
  tenantId: string,
  contactId: string,
  eraseMessages: boolean,
): Promise<void> {
  return api<void>(
    `${CONTACTS(tenantId)}/${contactId}?erase_messages=${eraseMessages}`,
    { method: "DELETE" },
  );
}

export function renameContactStage(
  tenantId: string,
  oldName: string,
  name: string,
): Promise<{ name: string }> {
  return api<{ name: string }>(`${CONTACTS(tenantId)}/stages`, {
    method: "PATCH",
    body: { old_name: oldName, name },
  });
}

export function listFollowUps(
  tenantId: string,
): Promise<{ follow_ups: FollowUp[] }> {
  return api<{ follow_ups: FollowUp[] }>(`tenants/${tenantId}/follow-ups`);
}

export function createFollowUp(
  tenantId: string,
  body: {
    conversation_id: string;
    contact_id: string;
    send_at: string;
    text: string;
  },
): Promise<FollowUp> {
  return api<FollowUp>(`tenants/${tenantId}/follow-ups`, {
    method: "POST",
    body,
  });
}

export function cancelFollowUp(
  tenantId: string,
  followUpId: string,
): Promise<void> {
  return api<void>(`tenants/${tenantId}/follow-ups/${followUpId}`, {
    method: "DELETE",
  });
}

/** `from`/`to` are inclusive ISO dates (YYYY-MM-DD); both omitted = last 30 days. */
function rangeQuery(from?: string, to?: string): string {
  const query = new URLSearchParams();
  if (from) query.set("from", from);
  if (to) query.set("to", to);
  return query.size ? `?${query.toString()}` : "";
}

export function handoffAnalytics(
  tenantId: string,
  from?: string,
  to?: string,
  channel?: string,
): Promise<HandoffAnalytics> {
  const query = new URLSearchParams(rangeQuery(from, to).replace(/^\?/, ""));
  if (channel) query.set("channel", channel);
  const suffix = query.size ? `?${query.toString()}` : "";
  return api<HandoffAnalytics>(`tenants/${tenantId}/analytics${suffix}`);
}

export function conversationTimeseries(
  tenantId: string,
  from?: string,
  to?: string,
): Promise<ConversationTimeseries> {
  return api<ConversationTimeseries>(
    `tenants/${tenantId}/analytics/timeseries${rangeQuery(from, to)}`,
  );
}

export interface Membership {
  tenant_id: string;
  tenant_name: string;
  tenant_slug: string;
  role: Role;
}

export interface Me {
  id: string;
  email: string;
  is_platform_staff: boolean;
  memberships: Membership[];
  /** Present only while email verification is on (W1.2). */
  email_verified?: boolean;
  /** Agency accounts only: how many organizations they may have, and have. */
  organization_limit?: number;
  organizations_used?: number;
}

export function authConfig(): Promise<{
  self_serve_signup: boolean;
  /** Present (true) only while email verification is on (W1.2). */
  email_verification?: boolean;
  /** Present (true) only while the setup wizard is on (W1.4). */
  onboarding_wizard?: boolean;
  /** Present (true) only while identity v2 is on: reset, two-step verification, team screens. */
  identity_v2?: boolean;
  /** Present (true) only while the Phase 5 people-across-channels view is on. */
  data_unification?: boolean;
  /** Present (true) only while client-owned bots are on (W2). */
  client_owned_bots?: boolean;
  /** True while META_NATIVE_ENABLED is on (Phase D): Meta channels run in Business Mind. */
  meta_native?: boolean;
}> {
  return api<{
    self_serve_signup: boolean;
    email_verification?: boolean;
    onboarding_wizard?: boolean;
    identity_v2?: boolean;
    data_unification?: boolean;
    client_owned_bots?: boolean;
    meta_native?: boolean;
  }>("auth/config");
}

export type LinkPlatform = "instagram" | "facebook" | "whatsapp";
export type LinkState = "linked" | "many_only" | "saas_only" | "conflict";

export interface CustomerLink {
  id: string;
  platform: LinkPlatform;
  state: LinkState;
  /** The username Many holds (people known only to Many); may be empty. */
  display_name: string | null;
  contact_id: string | null;
  contact_name: string | null;
  seen_at: string | null;
}

export function customerLinks(
  tenantId: string,
  filters: {
    platform?: string;
    state?: string;
    q?: string;
    limit?: number;
    offset?: number;
  } = {},
): Promise<{ total: number; items: CustomerLink[] }> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== "") query.set(key, String(value));
  }
  const suffix = query.size ? `?${query.toString()}` : "";
  return api<{ total: number; items: CustomerLink[] }>(
    `tenants/${tenantId}/customer-links${suffix}`,
  );
}

export type ErasureState =
  "requested" | "saas_erased" | "complete" | "needs_action";

export interface ErasureCase {
  id: string;
  platform: LinkPlatform;
  state: ErasureState;
  reason: string | null;
  /** A plain sentence for a state that needs attention; no technical detail. */
  message: string | null;
  created_at: string;
  completed_at: string | null;
}

export function eraseCustomerLink(
  tenantId: string,
  linkId: string,
  requestId: string,
): Promise<ErasureCase> {
  return api<ErasureCase>(
    `tenants/${tenantId}/customer-links/${linkId}/erase`,
    {
      method: "POST",
      body: { request_id: requestId },
    },
  );
}

export function erasureCases(
  tenantId: string,
): Promise<{ items: ErasureCase[] }> {
  return api<{ items: ErasureCase[] }>(`tenants/${tenantId}/erasure-cases`);
}

export function retryErasureCase(
  tenantId: string,
  caseId: string,
): Promise<ErasureCase> {
  return api<ErasureCase>(`tenants/${tenantId}/erasure-cases/${caseId}/retry`, {
    method: "POST",
  });
}

export interface CustomerOverview {
  range: { from: string; to: string; days: number };
  people: {
    source: string;
    by_platform: Record<
      string,
      {
        linked: number;
        many_only: number;
        saas_only: number;
        conflict: number;
        total: number;
      }
    >;
    known_to_outreach: number;
    known_to_chat: number;
  };
  chat: {
    source: string;
    contacts: number;
    new_contacts: number;
    conversations: number;
    handoffs: number;
    messages: { visitor: number; ai: number; agent: number };
  };
  ai: {
    source: string;
    calls: number;
    tokens: number;
    calls_with_cost: number;
    cost_usd: number;
  };
  /** The platform assistant's own usage, never part of the bots' numbers. */
  assistant_ai: { calls: number; tokens: number };
  not_available: string[];
}

export function customerOverview(
  tenantId: string,
  days: number,
): Promise<CustomerOverview> {
  return api<CustomerOverview>(
    `tenants/${tenantId}/customer-overview?days=${days}`,
  );
}

export interface AuditRow {
  source: "saas" | "many";
  at: string;
  action: string;
  summary: string;
  level: string;
  tenant_id: string | null;
}

export function combinedAudit(
  filters: { source?: string; tenant_id?: string; limit?: number } = {},
): Promise<{ items: AuditRow[]; many_unavailable: boolean; notes: string[] }> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== "") query.set(key, String(value));
  }
  const suffix = query.size ? `?${query.toString()}` : "";
  return api<{
    items: AuditRow[];
    many_unavailable: boolean;
    notes: string[];
  }>(`platform/combined-audit${suffix}`);
}

export function contactCustomerLinks(
  tenantId: string,
  contactId: string,
): Promise<{ items: CustomerLink[] }> {
  return api<{ items: CustomerLink[] }>(
    `tenants/${tenantId}/contacts/${contactId}/customer-links`,
  );
}

export interface Tenant {
  id: string;
  name: string;
  slug: string;
  status: string;
  /** Message retention override in days; null means the deployment default. */
  retention_days?: number | null;
  created_at: string;
}

export interface Bot {
  id: string;
  tenant_id: string;
  name: string;
  status: "draft" | "active" | "paused" | "archived";
  config: {
    assistant_name?: string;
    business_name?: string;
    business_description?: string;
    welcome_message?: { en?: string; ar?: string };
    opening_questions?: string[];
    default_language?: "en" | "ar";
    knowledge_language?: "en" | "ar";
    support_email?: string;
    support_phone?: string;
    colour?: string;
    position?: "left" | "right";
    handoff_enabled?: boolean;
    allowed_domains?: string[];
    avatar?: string;
    /** Widget colour slots and preset id (#14); absent = default look. */
    theme?: {
      preset?: string;
      header?: string;
      send_button?: string;
      user_bubble?: string;
      bot_bubble?: string;
      text?: string;
      launcher?: string;
    };
  };
  /** Staff-only; the API blanks it for members (#15). */
  tone_and_rules?: string | null;
  widget_locator?: string;
  created_at: string;
  updated_at: string;
}

export interface Conversation {
  id: string;
  channel: string;
  mode: string;
  status: string;
  contact_name: string | null;
  last_message_at: string | null;
  message_count: number;
  created_at: string;
}

export interface ConversationListResponse {
  conversations: Conversation[];
  total: number;
}

export interface AnalyticsSummaryResponse {
  messages: number;
  counted_messages: number;
  conversations: number;
  widget_opens: number;
  engagement_rate: number;
  avg_messages_per_conversation: number;
  message_distribution: Record<string, number>;
  fallback_rate: number;
  cannot_answer: number;
  needs_human: number;
  handoffs: number;
  avg_response_ms: number;
  leads: number;
  thumbs_up: number;
  thumbs_down: number;
}

export interface AnalyticsVolumeResponse {
  days: Array<{ day: string; visitor: number; assistant: number }>;
}

export interface AnalyticsTopQuestionsResponse {
  questions: Array<{ question: string; asked: number }>;
}

export interface AnalyticsUnansweredResponse {
  questions: Array<{ question: string; asked: number; last: string }>;
}

export interface AnalyticsLeadsResponse {
  trend: Array<{ day: string; leads: number }>;
  contacts: Array<{
    contact_id: string;
    display_name: string;
    email: string | null;
    phone: string | null;
    stage: string;
    created_at: string;
    conversations: number;
  }>;
}

export interface PlatformTenantRow {
  id: string;
  name: string;
  slug: string;
  status: string;
  plan_label: string;
  bots: number;
  seats: number;
  messages_this_month: number;
  last_activity: string | null;
}

export interface PlatformTenantDetail {
  tenant: {
    id: string;
    name: string;
    slug: string;
    status: string;
    plan_label: string;
    created_at: string;
  };
  counts: { members: number; bots: number };
  quota: {
    placeholder: true;
    plan: string;
    usage: Record<string, number>;
    limits: Record<string, number>;
  };
  bots: Array<{
    id: string;
    name: string;
    status: string;
    published: boolean;
    widget_state: string;
    source_count: number;
    last_ingestion_job_status: string | null;
    published_revision_id: string | null;
    published_at: string | null;
  }>;
  failed_jobs: Array<{ id: string; type: string; error: string | null }>;
  members: Array<{
    user_id: string;
    email: string;
    role: string;
    status: string;
    agency?: boolean;
  }>;
  pending_invitations: Array<{ id: string; email: string; role: string }>;
  recent_audit: Array<{
    action: string;
    actor: string | null;
    target: string | null;
    at: string;
  }>;
  usage_events: number;
}

export interface PlatformJob {
  id: string;
  tenant_id: string;
  bot_id: string;
  type: string;
  status: string;
  attempts: number;
  run_at: string;
  updated_at: string;
  error: string | null;
}

export interface PlatformAnalytics {
  tenants: number;
  bots: number;
  conversations: number;
  messages: number;
  handoffs: number;
  handoff_rate: number;
  clients: Array<{
    tenant_id: string;
    name: string;
    plan_label: string;
    usage: Record<string, number>;
  }>;
}

export interface PlatformQuotaPlans {
  placeholder: true;
  plans: Record<string, Record<string, number>>;
}

export interface TenantQuotaStatus {
  placeholder: true;
  plan: string;
  usage: Record<string, number>;
  limits: Record<string, number>;
  /** Counters at 80% or more of the limit. */
  warnings: string[];
  /** Subset of `warnings` with used >= limit (B3 BE-7); the rest are approaching. */
  at_limit?: string[];
  measured_tokens_this_month: number;
}

export async function tenantQuota(
  tenantId: string,
): Promise<TenantQuotaStatus> {
  return api(`tenants/${tenantId}/quota`);
}

// --- delegated channels (P6: docs/17) --------------------------------------

export type ChannelHealth = "healthy" | "degraded" | "unhealthy" | "unknown";

export interface TenantChannel {
  channel: string;
  display_name: string;
  status: string;
  health_status: ChannelHealth;
  last_event_at: string | null;
}

/** Client roles see a read-only "Connected channels" card on Overview only. */
export async function listTenantChannels(
  tenantId: string,
): Promise<{ items: TenantChannel[] }> {
  return api(`tenants/${tenantId}/channels`);
}

export interface PlatformChannelConnection {
  id: string;
  tenant_id: string;
  bot_id: string;
  channel: string;
  display_name: string;
  many_base_url: string | null;
  many_channel_ref: string | null;
  status: string;
  ai_enabled: boolean;
  secret_key_version: number;
  secret_rotated_at: string | null;
  prev_secret_expires_at: string | null;
  health_status: ChannelHealth;
  health_reason: string | null;
  health_detail: string | null;
  health_updated_at: string | null;
  last_event_at: string | null;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export async function listChannelConnections(tenantId?: string): Promise<{
  items: PlatformChannelConnection[];
}> {
  const suffix = tenantId ? `?tenant_id=${encodeURIComponent(tenantId)}` : "";
  return api(`platform/channel-connections${suffix}`);
}

export async function createChannelConnection(payload: {
  tenant_id: string;
  bot_id: string;
  channel: string;
  display_name: string;
  many_base_url: string;
  many_channel_ref?: string;
  start_paused?: boolean;
}): Promise<PlatformChannelConnection & { secret: string }> {
  return api("platform/channel-connections", { method: "POST", body: payload });
}

export async function updateChannelConnection(
  connectionId: string,
  patch: {
    display_name?: string;
    many_base_url?: string;
    many_channel_ref?: string;
    ai_enabled?: boolean;
  },
): Promise<PlatformChannelConnection> {
  return api(`platform/channel-connections/${connectionId}`, {
    method: "PATCH",
    body: patch,
  });
}

export async function channelConnectionStatusAction(
  connectionId: string,
  action: "pause" | "resume" | "revoke",
): Promise<PlatformChannelConnection> {
  return api(`platform/channel-connections/${connectionId}/${action}`, {
    method: "POST",
    body: {},
  });
}

export async function rotateChannelSecret(
  connectionId: string,
): Promise<PlatformChannelConnection & { secret: string }> {
  return api(`platform/channel-connections/${connectionId}/rotate-secret`, {
    method: "POST",
    body: {},
  });
}

/**
 * Staff "Connect to SaaS" (Facebook and WhatsApp): the server makes a new secret, hands it to
 * Many itself and turns delegation on. No secret ever reaches the browser. Answers 404 while
 * CHANNEL_AUTO_DELEGATE_ENABLED is off.
 */
export async function connectChannelDelegation(
  connectionId: string,
): Promise<PlatformChannelConnection & { delegation: "enabled" }> {
  return api(
    `platform/channel-connections/${connectionId}/connect-delegation`,
    {
      method: "POST",
      body: {},
    },
  );
}

/** Staff "Check now": one signed pull to Many; returns the updated state. */
export async function checkChannelHealth(
  connectionId: string,
): Promise<PlatformChannelConnection> {
  return api(`platform/channel-connections/${connectionId}/check-health`, {
    method: "POST",
    body: {},
  });
}

export async function platformQuotas(): Promise<PlatformQuotaPlans> {
  return api("platform/quotas");
}

export async function platformJobHealth(): Promise<{
  counts: Record<string, number>;
  jobs: PlatformJob[];
}> {
  return api("platform/operations/jobs");
}

export async function platformJobAction(
  jobId: string,
  action: "retry" | "cancel",
  reason: string,
): Promise<{ id: string; status: string }> {
  return api(`platform/operations/jobs/${jobId}/${action}`, {
    method: "POST",
    body: { reason },
  });
}

export async function platformAnalytics(): Promise<PlatformAnalytics> {
  return api("platform/analytics");
}

export async function platformAudit(query: string): Promise<{
  events: Array<{
    tenant_id: string | null;
    action: string;
    actor_user_id: string | null;
    target_type: string | null;
    target_id: string | null;
    created_at: string;
  }>;
}> {
  const suffix = query ? `?q=${encodeURIComponent(query)}` : "";
  return api(`platform/audit${suffix}`);
}

export async function platformAssignPlan(
  tenantId: string,
  planLabel: string,
  reason: string,
): Promise<{ tenant_id: string; plan_label: string }> {
  return api(`platform/tenants/${tenantId}/plan`, {
    method: "PATCH",
    body: { plan_label: planLabel, reason },
  });
}

export async function platformQuotaOverride(
  tenantId: string,
  limits: Record<string, number>,
  reason: string,
): Promise<{ tenant_id: string; limits: Record<string, number> }> {
  return api(`platform/tenants/${tenantId}/quota-overrides`, {
    method: "PATCH",
    body: { limits, reason },
  });
}

export async function platformPauseBot(
  botId: string,
  reason: string,
): Promise<{ bot_id: string; status: string }> {
  return api(`platform/bots/${botId}/pause`, {
    method: "POST",
    body: { reason },
  });
}

export interface ConversationDetailResponse {
  conversation: Conversation;
  messages: Array<{
    id: string;
    sender_type: string;
    text: string;
    citations: Array<{
      chunk_id: string;
      title?: string | null;
      heading?: string | null;
      source_url?: string | null;
      page_ref?: string | null;
    }>;
    can_answer: boolean | null;
    needs_human: boolean;
    created_at: string;
  }>;
}

export interface InboxConversation {
  connection_status?: "active" | "paused" | "revoked";
  /** P6-05b: display name of the Many connection (channel rows only). */
  connection_name?: string | null;
  id: string;
  bot_id: string;
  contact_id: string | null;
  /** Null when the conversation has no contact yet (B3 BE-6). */
  contact_name?: string | null;
  created_at?: string;
  channel: string;
  mode: string;
  status: string;
  assigned_user_id: string | null;
  handoff_reason: string | null;
  last_message_at: string | null;
  last_message?: string | null;
  unread_count?: number;
  tags?: string[];
  /** Set when the conversation originated from a Many campaign (P6-02 origin). */
  campaign_name?: string;
  /** The latest comment automation that wrote in this conversation. */
  automation?: AutomationLabel | null;
}

/** Label of a message a comment automation sent, or of the comment or tap it answered. */
export interface AutomationLabel {
  campaign_id: string;
  name: string;
  platform: string;
  kind: "comment" | "follow_card" | "tap" | "message";
}

export interface InboxResponse {
  conversations: InboxConversation[];
  total: number;
  limit: number;
  offset: number;
}

export interface InboxCounts {
  waiting_human: number;
  assigned_to_me: number;
  unread_messages: number;
  unread_conversations: number;
}

export interface InboxMessage {
  delivery_status?:
    "pending" | "sent" | "delivered" | "read" | "failed" | "unconfirmed" | null;
  error_code?: string | null;
  id: string;
  sender_type: string;
  /** Set only when sender_type is "automation". */
  automation?: AutomationLabel | null;
  sender_user_id?: string | null;
  text: string;
  citations: Array<{
    chunk_id: string;
    title?: string | null;
    heading?: string | null;
    source_url?: string | null;
    page_ref?: string | null;
  }>;
  can_answer: boolean | null;
  needs_human: boolean;
  feedback?: Array<"up" | "down">;
  created_at: string;
}

export interface InboxThread {
  conversation: InboxConversation;
  messages: InboxMessage[];
}

export async function listInbox(
  tenantId: string,
  filters: Record<string, string | number | boolean | undefined> = {},
): Promise<InboxResponse> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== "") query.set(key, String(value));
  }
  const suffix = query.size ? `?${query.toString()}` : "";
  return api<InboxResponse>(`tenants/${tenantId}/inbox${suffix}`);
}

export async function inboxCounts(tenantId: string): Promise<InboxCounts> {
  return api<InboxCounts>(`tenants/${tenantId}/inbox/counts`);
}

export async function getInboxThread(
  tenantId: string,
  conversationId: string,
): Promise<InboxThread> {
  return api<InboxThread>(
    `tenants/${tenantId}/conversations/${conversationId}`,
  );
}

export async function inboxAction(
  tenantId: string,
  conversationId: string,
  action: "takeover" | "return-to-ai" | "resolve" | "assign",
  body?: unknown,
): Promise<unknown> {
  return api(`tenants/${tenantId}/conversations/${conversationId}/${action}`, {
    method: "POST",
    ...(body === undefined ? {} : { body }),
  });
}

export async function sendAgentReply(
  tenantId: string,
  conversationId: string,
  text: string,
): Promise<{ message: InboxMessage }> {
  return api(`tenants/${tenantId}/conversations/${conversationId}/messages`, {
    method: "POST",
    body: { text },
  });
}

/** Send again a channel message that failed while the connection was paused. */
export async function resendChannelMessage(
  tenantId: string,
  conversationId: string,
  messageId: string,
): Promise<{ message: { id: string; delivery_status: string } }> {
  return api(
    `tenants/${tenantId}/conversations/${conversationId}/messages/${messageId}/resend`,
    { method: "POST" },
  );
}

export async function addConversationNote(
  tenantId: string,
  conversationId: string,
  text: string,
): Promise<void> {
  return api(`tenants/${tenantId}/conversations/${conversationId}/notes`, {
    method: "POST",
    body: { text },
  });
}

export async function markInboxRead(
  tenantId: string,
  conversationId: string,
): Promise<void> {
  return api(`tenants/${tenantId}/inbox/${conversationId}/read`, {
    method: "POST",
  });
}

export async function addInboxTag(
  tenantId: string,
  conversationId: string,
  tag: string,
): Promise<{ tags: string[] }> {
  return api(`tenants/${tenantId}/inbox/${conversationId}/tags`, {
    method: "POST",
    body: { tag },
  });
}

export async function removeInboxTag(
  tenantId: string,
  conversationId: string,
  tag: string,
): Promise<{ tags: string[] }> {
  return api(
    `tenants/${tenantId}/inbox/${conversationId}/tags/${encodeURIComponent(tag)}`,
    { method: "DELETE" },
  );
}

export interface WidgetSendMessageResponse {
  conversation_id: string;
  visitor_message: { id: string; text: string; created_at: string };
  ai_message: {
    id: string;
    text: string;
    citations: Array<{
      chunk_id: string;
      title?: string | null;
      source_url?: string | null;
    }>;
    can_answer: boolean | null;
    needs_human: boolean;
    created_at: string;
  };
  kind: string;
  language: string;
}

export interface Member {
  user_id: string;
  email: string;
  role: Role;
  status: string;
  joined_at: string;
}

export interface Invitation {
  id: string;
  email: string;
  role: Role;
  expires_at: string;
  created_at: string;
  expired: boolean;
  // Only present in create/resend responses (one-time link).
  link_path?: string;
}

export interface AuthPayload {
  me: Me;
}

function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const entry = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith(`${name}=`));
  return entry ? decodeURIComponent(entry.slice(name.length + 1)) : null;
}

function extractCsrfFromSetCookie(headers: Headers): string | null {
  // Some responses set the csrf cookie while the document.cookie mirror may not
  // be ready yet right after login; prefer the live cookie, fall back to the header.
  const raw = headers.get("set-cookie");
  if (!raw) return null;
  const match = raw
    .split(", ")
    .find((cookie) => cookie.startsWith(`${CSRF_COOKIE}=`));
  if (!match) return null;
  return decodeURIComponent(match.slice(CSRF_COOKIE.length + 1).split(";")[0]);
}

let csrfToken: string | null = null;

export function rememberCsrfFrom(headers: Headers): void {
  csrfToken =
    readCookie(CSRF_COOKIE) ?? extractCsrfFromSetCookie(headers) ?? csrfToken;
}

export function csrfHeader(): Record<string, string> {
  const value = readCookie(CSRF_COOKIE) ?? csrfToken;
  return value ? { "X-CSRF-Token": value } : {};
}

interface ApiOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
  /** Accept 401 responses instead of triggering the global sign-out redirect. */
  tolerate401?: boolean;
}

const WRITES_REQUIRING_CSRF = new Set(["POST", "PATCH", "PUT", "DELETE"]);

export async function api<T>(
  path: string,
  options: ApiOptions = {},
): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = {};
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (WRITES_REQUIRING_CSRF.has(method)) Object.assign(headers, csrfHeader());

  const response = await fetch(`/api/v1/${path}`, {
    method,
    headers,
    credentials: "same-origin",
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  rememberCsrfFrom(response.headers);

  if (response.status === 204) return undefined as T;

  let payload: unknown = null;
  const text = await response.text();
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }

  if (!response.ok) {
    const error = (
      payload as {
        error?: {
          code?: string;
          message?: string;
          request_id?: string;
          details?: { fields?: FieldError[] } & Record<string, unknown>;
        };
      }
    )?.error;
    // Global rule: an expired/invalid session sends the user back to the login page.
    // The SessionProvider listens for this event and navigates (no hard reload needed).
    if (
      !options.tolerate401 &&
      response.status === 401 &&
      typeof window !== "undefined"
    ) {
      window.dispatchEvent(new CustomEvent("session-expired"));
    }
    throw new ApiError(
      error?.code ?? "UNKNOWN_ERROR",
      response.status,
      error?.message ?? `Request failed (${response.status}).`,
      error?.request_id,
      error?.details?.fields ?? [],
      error?.details,
    );
  }
  return payload as T;
}

// --- contract helpers ------------------------------------------------------

export async function register(
  email: string,
  password: string,
  inviteToken?: string,
  website?: string,
): Promise<Me> {
  return api<Me>("auth/register", {
    method: "POST",
    // `website` is the A6 honeypot: sent only when something filled the hidden field.
    body: {
      email,
      password,
      invite_token: inviteToken,
      ...(website ? { website } : {}),
    },
  });
}

export async function login(
  email: string,
  password: string,
  mfaCode?: string,
): Promise<Me> {
  return api<Me>("auth/login", {
    method: "POST",
    body: mfaCode
      ? { email, password, mfa_code: mfaCode }
      : { email, password },
  });
}

export async function logout(): Promise<void> {
  // Logout may already be signed out; never surface an error here.
  try {
    await api<unknown>("auth/logout", { method: "POST", tolerate401: true });
  } finally {
    void 0;
  }
}

export async function changePassword(
  currentPassword: string,
  newPassword: string,
): Promise<void> {
  // On success the API rotates this session (fresh cookie) and revokes every
  // other session of the user; this context stays signed in.
  await api<unknown>("auth/change-password", {
    method: "POST",
    body: { current_password: currentPassword, new_password: newPassword },
  });
}

export async function me(): Promise<Me> {
  return api<Me>("auth/me", { tolerate401: true });
}

export async function createTenant(name: string): Promise<Tenant> {
  return api<Tenant>("tenants", { method: "POST", body: { name } });
}

export interface TenantSummary {
  organization_id: string;
  organization_name: string;
  /** owner, admin, manager, agent, viewer, or platform_staff. */
  role: string;
  role_cap: string | null;
  via_agency: boolean;
}

/** Who am I here. 404 while identity v2 is off: the caller then falls back to the stored role. */
export async function tenantSummary(tenantId: string): Promise<TenantSummary> {
  return api<TenantSummary>(`tenants/${tenantId}/summary`);
}

export async function getTenant(tenantId: string): Promise<Tenant> {
  return api<Tenant>(`tenants/${tenantId}`);
}

export interface TenantAuditEvent {
  id: string;
  action: string;
  actor_user_id: string | null;
  target_type: string | null;
  target_id: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export async function tenantAudit(
  tenantId: string,
  query = "",
): Promise<{ events: TenantAuditEvent[] }> {
  const suffix = query ? `?q=${encodeURIComponent(query)}` : "";
  return api(`tenants/${tenantId}/data/audit${suffix}`);
}

export async function exportTenantData(
  tenantId: string,
): Promise<Record<string, unknown>> {
  return api(`tenants/${tenantId}/data/export`);
}

export async function deleteTenantData(
  tenantId: string,
  confirmName: string,
  reason: string,
): Promise<void> {
  await api(`tenants/${tenantId}/data`, {
    method: "DELETE",
    body: { confirm_name: confirmName, reason },
  });
}

export async function listBots(
  tenantId: string,
  includeArchived = false,
): Promise<Bot[]> {
  return api<Bot[]>(
    `tenants/${tenantId}/bots${includeArchived ? "?include_archived=true" : ""}`,
  );
}

/** What the caller may do on the bot screens of one organization (W2). Display only. */
export interface Capabilities {
  client_owned: boolean;
  manage_bots: boolean;
  view_tone: boolean;
  edit_knowledge: boolean;
  use_playground: boolean;
  view_readiness: boolean;
}
export async function capabilities(tenantId: string): Promise<Capabilities> {
  return api<Capabilities>(`capabilities/${tenantId}`);
}

export async function createBot(tenantId: string, name: string): Promise<Bot> {
  return api<Bot>(`tenants/${tenantId}/bots`, {
    method: "POST",
    body: { name },
  });
}

export async function getBot(tenantId: string, botId: string): Promise<Bot> {
  return api<Bot>(`tenants/${tenantId}/bots/${botId}`);
}

export async function patchBot(
  tenantId: string,
  botId: string,
  patch: {
    name?: string;
    status?: "active" | "paused";
    config?: Record<string, unknown>;
    tone_and_rules?: string | null;
  },
): Promise<Bot> {
  return api<Bot>(`tenants/${tenantId}/bots/${botId}`, {
    method: "PATCH",
    body: patch,
  });
}

export type ReadinessStatus = "ok" | "todo" | "warning";
export interface ReadinessItem {
  id: string;
  label: string;
  status: ReadinessStatus;
  detail: string;
  section: "contact" | "messages" | "access" | "knowledge" | "tier";
}
export interface Readiness {
  ready: boolean;
  items: ReadinessItem[];
}
export async function getBotReadiness(
  tenantId: string,
  botId: string,
): Promise<Readiness> {
  return api<Readiness>(`tenants/${tenantId}/bots/${botId}/readiness`);
}

export async function archiveBot(
  tenantId: string,
  botId: string,
): Promise<Bot> {
  return api<Bot>(`tenants/${tenantId}/bots/${botId}`, { method: "DELETE" });
}

export async function listConversations(
  tenantId: string,
  botId: string,
  status?: string,
): Promise<ConversationListResponse> {
  const suffix = status ? `?status=${encodeURIComponent(status)}` : "";
  return api<ConversationListResponse>(
    `tenants/${tenantId}/bots/${botId}/conversations${suffix}`,
  );
}

export async function getConversation(
  tenantId: string,
  botId: string,
  conversationId: string,
): Promise<ConversationDetailResponse> {
  return api<ConversationDetailResponse>(
    `tenants/${tenantId}/bots/${botId}/conversations/${conversationId}`,
  );
}

export async function deleteConversation(
  tenantId: string,
  botId: string,
  conversationId: string,
): Promise<{ status: string }> {
  return api<{ status: string }>(
    `tenants/${tenantId}/bots/${botId}/conversations/${conversationId}`,
    { method: "DELETE" },
  );
}

export async function updateTenant(
  tenantId: string,
  patch: { retention_days?: number | null },
): Promise<Tenant> {
  return api<Tenant>(`tenants/${tenantId}`, { method: "PATCH", body: patch });
}

function analyticsPath(
  tenantId: string,
  botId: string,
  view: string,
  from: string,
  to: string,
): string {
  return `tenants/${tenantId}/bots/${botId}/analytics/${view}?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`;
}

export async function analyticsSummary(
  tenantId: string,
  botId: string,
  from: string,
  to: string,
): Promise<AnalyticsSummaryResponse> {
  return api<AnalyticsSummaryResponse>(
    analyticsPath(tenantId, botId, "summary", from, to),
  );
}

export async function analyticsVolume(
  tenantId: string,
  botId: string,
  from: string,
  to: string,
): Promise<AnalyticsVolumeResponse> {
  return api<AnalyticsVolumeResponse>(
    analyticsPath(tenantId, botId, "volume", from, to),
  );
}

export async function analyticsTopQuestions(
  tenantId: string,
  botId: string,
  from: string,
  to: string,
): Promise<AnalyticsTopQuestionsResponse> {
  return api<AnalyticsTopQuestionsResponse>(
    analyticsPath(tenantId, botId, "top-questions", from, to),
  );
}

export async function analyticsUnanswered(
  tenantId: string,
  botId: string,
  from: string,
  to: string,
): Promise<AnalyticsUnansweredResponse> {
  return api<AnalyticsUnansweredResponse>(
    analyticsPath(tenantId, botId, "unanswered", from, to),
  );
}

export async function analyticsLeads(
  tenantId: string,
  botId: string,
  from: string,
  to: string,
): Promise<AnalyticsLeadsResponse> {
  return api<AnalyticsLeadsResponse>(
    analyticsPath(tenantId, botId, "leads", from, to),
  );
}

// --- platform console (P4-06; staff-only, guarded server-side) -------------

export async function platformMe(): Promise<Me> {
  return api<Me>("platform/me");
}

export interface PlatformBotRow {
  id: string;
  name: string;
  organization: { id: string; name: string };
  status: string;
  widget_state: string;
  source_count: number;
  last_ingestion_job_status: string | null;
  published_revision_id: string | null;
}
export function platformBots(query = "") {
  return api<{ bots: PlatformBotRow[]; total: number }>(
    `platform/bots?${query}`,
  );
}
export function platformCreateBot(organization_id: string, name: string) {
  return api<Bot>("platform/bots", {
    method: "POST",
    body: { organization_id, name },
  });
}

export type ClientRole = Role;
export interface StaffUser {
  id: string;
  email: string;
  phone: string | null;
  is_active: boolean;
  created_at: string;
  memberships: Array<{
    organization_id: string;
    organization_name: string;
    role: ClientRole;
    status: string;
  }>;
}
export interface PasswordChoice {
  password?: string;
  generate?: boolean;
}
export interface IssuedUser {
  user: StaffUser;
  generated_password: string | null;
}
export function platformUsers(query = "") {
  return api<{ users: StaffUser[]; total: number }>(`platform/users?${query}`);
}
export function platformUser(id: string) {
  return api<StaffUser>(`platform/users/${id}`);
}
export function platformCreateUser(
  body: PasswordChoice & {
    email: string;
    phone?: string;
    organization_id?: string;
    role?: ClientRole;
  },
) {
  return api<IssuedUser>("platform/users", { method: "POST", body });
}
export function platformAssignUser(
  id: string,
  organization_id: string,
  role: ClientRole,
) {
  return api<StaffUser>(`platform/users/${id}/memberships`, {
    method: "POST",
    body: { organization_id, role },
  });
}
export function platformUserRole(
  id: string,
  organization: string,
  role: ClientRole,
) {
  return api<StaffUser>(`platform/users/${id}/memberships/${organization}`, {
    method: "PATCH",
    body: { role },
  });
}
export function platformRemoveUser(id: string, organization: string) {
  return api<void>(`platform/users/${id}/memberships/${organization}`, {
    method: "DELETE",
  });
}
export function platformResetPassword(id: string, body: PasswordChoice) {
  return api<IssuedUser>(`platform/users/${id}/password`, {
    method: "POST",
    body,
  });
}
export function platformUserActive(id: string, active: boolean) {
  return api<StaffUser>(
    `platform/users/${id}/${active ? "reactivate" : "deactivate"}`,
    { method: "POST" },
  );
}

export async function platformTenants(query: string): Promise<{
  tenants: PlatformTenantRow[];
  total: number;
}> {
  const suffix = query ? `?${query}` : "";
  return api<{ tenants: PlatformTenantRow[]; total: number }>(
    `platform/tenants${suffix}`,
  );
}

export async function platformTenantDetail(
  tenantId: string,
): Promise<PlatformTenantDetail> {
  return api<PlatformTenantDetail>(`platform/tenants/${tenantId}`);
}

export async function platformSetAgency(
  userId: string,
  agency: boolean,
): Promise<void> {
  await api(`platform/users/${userId}/agency`, {
    method: "PATCH",
    body: { agency },
  });
}

export async function platformCreateOrganization(payload: {
  name: string;
  plan_label: string;
}): Promise<{
  id: string;
  name: string;
  slug: string;
  plan_label: string;
  status: string;
  created_at: string;
}> {
  return api("platform/tenants", { method: "POST", body: payload });
}

export async function platformUpdateOrganization(
  tenantId: string,
  payload: { name: string; status: string },
): Promise<{
  id: string;
  name: string;
  slug: string;
  plan_label: string;
  status: string;
  created_at: string;
}> {
  return api(`platform/tenants/${tenantId}`, {
    method: "PATCH",
    body: payload,
  });
}

export async function platformPlanOptions(): Promise<PlatformQuotaPlans> {
  return api("platform/quotas");
}

/** Fetch every staff-visible organization, including those beyond the API page cap. */
export async function allPlatformTenants(): Promise<PlatformTenantRow[]> {
  const tenants: PlatformTenantRow[] = [];
  let total: number;
  do {
    const page = await platformTenants(`limit=200&offset=${tenants.length}`);
    tenants.push(...page.tenants);
    total = page.total;
    if (page.tenants.length === 0) break;
  } while (tenants.length < total);
  return tenants;
}

export async function listMembers(tenantId: string): Promise<Member[]> {
  return api<Member[]>(`tenants/${tenantId}/members`);
}

export async function updateMemberRole(
  tenantId: string,
  userId: string,
  role: Role,
): Promise<Member> {
  return api<Member>(`tenants/${tenantId}/members/${userId}`, {
    method: "PATCH",
    body: { role },
  });
}

export async function removeMember(
  tenantId: string,
  userId: string,
): Promise<void> {
  await api<unknown>(`tenants/${tenantId}/members/${userId}`, {
    method: "DELETE",
  });
}

export async function listInvitations(tenantId: string): Promise<Invitation[]> {
  return api<Invitation[]>(`tenants/${tenantId}/invitations`);
}

export async function createInvitation(
  tenantId: string,
  email: string,
  role: Role,
): Promise<Invitation> {
  return api<Invitation>(`tenants/${tenantId}/invitations`, {
    method: "POST",
    body: { email, role },
  });
}

export async function resendInvitation(
  tenantId: string,
  invitationId: string,
): Promise<Invitation> {
  return api<Invitation>(
    `tenants/${tenantId}/invitations/${invitationId}/resend`,
    {
      method: "POST",
    },
  );
}

export async function revokeInvitation(
  tenantId: string,
  invitationId: string,
): Promise<void> {
  await api<unknown>(`tenants/${tenantId}/invitations/${invitationId}`, {
    method: "DELETE",
  });
}

export async function acceptInvitation(token: string): Promise<Me> {
  return api<Me>("invitations/accept", {
    method: "POST",
    body: { token },
    tolerate401: true,
  });
}

// --- knowledge (P2) ---------------------------------------------------------

export type KnowledgeSourceKind = "pdf" | "docx" | "txt" | "md" | "qa_csv";
export type KnowledgeSourceStatus =
  "stored" | "queued" | "ingested" | "failed" | "removed";

export interface KnowledgeSource {
  id: string;
  kind: KnowledgeSourceKind;
  original_name: string;
  storage_key: string;
  size_bytes: number;
  sha256: string;
  status: KnowledgeSourceStatus;
  error: string | null;
  row_errors: { row: number; reason: string }[] | null;
  valid_rows: number | null;
  total_rows: number | null;
  created_at: string;
  /** Reserved evidence slots for this file's documents. */
  always_include: boolean;
  /** Upload only: this file matched an existing source, nothing new was stored. */
  duplicate: boolean;
  message: string | null;
}

export type KnowledgeJobStatus =
  "pending" | "running" | "succeeded" | "failed" | "cancelled";

export interface KnowledgeJob {
  id: string;
  status: KnowledgeJobStatus;
  type: string;
  source_ids: string[];
  attempts: number;
  max_attempts: number;
  error: string | null;
  cancel_requested: boolean;
  run_at: string;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface KnowledgeDocument {
  id: string;
  source_id: string;
  title: string;
  heading: string | null;
  source_url: string | null;
  page_ref: string;
  language: string;
  priority: number;
  text: string;
  total_chars: number;
  chunk_count: number;
  status: string;
  warnings: string[];
  created_at: string;
}

export interface KnowledgeChunk {
  id: string;
  document_id: string;
  title: string;
  heading: string | null;
  text: string;
  language: string;
  priority: number;
  ordinal: number;
}

export interface KnowledgeRevision {
  id: string;
  status: "draft" | "published" | "archived";
  published_at: string | null;
  created_at: string;
  is_current: boolean;
  document_count: number;
  chunk_count: number;
  embedding?: {
    ready: boolean;
    embedded_chunks: number;
    chunk_count: number;
    retrieval_mode: "hybrid" | "keyword_only";
  };
}

export interface RevisionsResponse {
  revisions: KnowledgeRevision[];
  published_revision_id: string | null;
}

const KNOWLEDGE_ROOT = (tenantId: string, botId: string): string =>
  `tenants/${tenantId}/bots/${botId}`;

export async function listSources(
  tenantId: string,
  botId: string,
): Promise<KnowledgeSource[]> {
  return api<KnowledgeSource[]>(`${KNOWLEDGE_ROOT(tenantId, botId)}/sources`);
}

/** Multipart upload; the CSRF header is added like every write. */
export async function uploadSources(
  tenantId: string,
  botId: string,
  files: File[],
): Promise<KnowledgeSource[]> {
  const form = new FormData();
  for (const file of files) {
    form.append("files", file);
  }
  const method = "POST";
  const headers: Record<string, string> = csrfHeader();
  const response = await fetch(
    `/api/v1/${KNOWLEDGE_ROOT(tenantId, botId)}/sources/files`,
    { method, headers, credentials: "same-origin", body: form },
  );
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const error = (
      payload as { error?: { code?: string; message?: string } } | null
    )?.error;
    throw new ApiError(
      error?.code ?? "UNKNOWN_ERROR",
      response.status,
      error?.message ?? `Upload failed (${response.status}).`,
    );
  }
  return (payload ?? []) as KnowledgeSource[];
}

/** Upload a new version of a source; ingest again to apply it. */
export async function replaceSource(
  tenantId: string,
  botId: string,
  sourceId: string,
  file: File,
): Promise<KnowledgeSource> {
  const form = new FormData();
  form.append("file", file);
  const response = await fetch(
    `/api/v1/${KNOWLEDGE_ROOT(tenantId, botId)}/sources/${sourceId}/replace`,
    {
      method: "POST",
      headers: csrfHeader(),
      credentials: "same-origin",
      body: form,
    },
  );
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const error = (
      payload as { error?: { code?: string; message?: string } } | null
    )?.error;
    throw new ApiError(
      error?.code ?? "UNKNOWN_ERROR",
      response.status,
      error?.message ?? `Replace failed (${response.status}).`,
    );
  }
  return payload as KnowledgeSource;
}

/** Remove a file from the draft; published knowledge is unchanged until publish. */
export async function deleteSource(
  tenantId: string,
  botId: string,
  sourceId: string,
): Promise<void> {
  await api<void>(`${KNOWLEDGE_ROOT(tenantId, botId)}/sources/${sourceId}`, {
    method: "DELETE",
  });
}

/** Remove several files from the draft in one all-or-nothing call. */
export async function bulkDeleteSources(
  tenantId: string,
  botId: string,
  sourceIds: string[],
): Promise<{ deleted: number }> {
  return api<{ deleted: number }>(
    `${KNOWLEDGE_ROOT(tenantId, botId)}/sources/bulk-delete`,
    { method: "POST", body: { source_ids: sourceIds } },
  );
}

export async function setSourceAlwaysInclude(
  tenantId: string,
  botId: string,
  sourceId: string,
  enabled: boolean,
): Promise<KnowledgeSource> {
  return api<KnowledgeSource>(
    `${KNOWLEDGE_ROOT(tenantId, botId)}/sources/${sourceId}/always-include`,
    { method: "PUT", body: { enabled } },
  );
}

export async function qaTemplateHref(
  tenantId: string,
  botId: string,
): Promise<string> {
  return `/api/v1/${KNOWLEDGE_ROOT(tenantId, botId)}/sources/qa-template`;
}

export async function startIngestion(
  tenantId: string,
  botId: string,
  sourceIds: string[] | null = null,
): Promise<KnowledgeJob> {
  return api<KnowledgeJob>(`${KNOWLEDGE_ROOT(tenantId, botId)}/ingestion`, {
    method: "POST",
    body: sourceIds ? { source_ids: sourceIds } : {},
  });
}

export async function listJobs(
  tenantId: string,
  botId: string,
): Promise<KnowledgeJob[]> {
  return api<KnowledgeJob[]>(`${KNOWLEDGE_ROOT(tenantId, botId)}/jobs`);
}

export async function retryJob(
  tenantId: string,
  botId: string,
  jobId: string,
): Promise<KnowledgeJob> {
  return api<KnowledgeJob>(
    `${KNOWLEDGE_ROOT(tenantId, botId)}/jobs/${jobId}/retry`,
    { method: "POST" },
  );
}

export async function cancelJob(
  tenantId: string,
  botId: string,
  jobId: string,
): Promise<KnowledgeJob> {
  return api<KnowledgeJob>(
    `${KNOWLEDGE_ROOT(tenantId, botId)}/jobs/${jobId}/cancel`,
    { method: "POST" },
  );
}

export async function listDocuments(
  tenantId: string,
  botId: string,
  options: { sourceId?: string; revision?: "published" | "draft" } = {},
): Promise<KnowledgeDocument[]> {
  const params = new URLSearchParams();
  if (options.sourceId) params.set("source_id", options.sourceId);
  params.set("revision", options.revision ?? "published");
  return api<KnowledgeDocument[]>(
    `${KNOWLEDGE_ROOT(tenantId, botId)}/documents?${params.toString()}`,
  );
}

export async function listDocumentChunks(
  tenantId: string,
  botId: string,
  documentId: string,
): Promise<KnowledgeChunk[]> {
  return api<KnowledgeChunk[]>(
    `${KNOWLEDGE_ROOT(tenantId, botId)}/documents/${documentId}/chunks`,
  );
}

export async function listRevisions(
  tenantId: string,
  botId: string,
): Promise<RevisionsResponse> {
  return api<RevisionsResponse>(`${KNOWLEDGE_ROOT(tenantId, botId)}/revisions`);
}

export async function publishRevision(
  tenantId: string,
  botId: string,
  revisionId: string,
): Promise<{ revision_id: string; status: string; changed: boolean }> {
  return api<{
    revision_id: string;
    status: string;
    changed: boolean;
  }>(`${KNOWLEDGE_ROOT(tenantId, botId)}/revisions/${revisionId}/publish`, {
    method: "POST",
  });
}

// --- playground (P3-04) ------------------------------------------------------

export interface PlaygroundMessage {
  id: string;
  sender_type: "visitor" | "ai" | "agent" | "system";
  text: string;
  citations:
    | {
        chunk_id: string;
        title: string;
        heading?: string | null;
        source_url?: string | null;
      }[]
    | null;
  can_answer: boolean | null;
  needs_human: boolean;
  response_ms: number | null;
  created_at: string;
}

export interface PlaygroundTurnResponse {
  conversation_id: string;
  mode: string;
  status: string;
  visitor_message: { id: string; text: string; created_at: string };
  ai_message: {
    id: string;
    text: string;
    citations: {
      chunk_id: string;
      title: string;
      heading?: string | null;
      source_url?: string | null;
    }[];
    can_answer: boolean;
    needs_human: boolean;
    response_ms: number | null;
    created_at: string;
  };
  kind: string;
  language: string;
}

export async function playgroundTurn(
  tenantId: string,
  botId: string,
  text: string,
  knowledge: PlaygroundKnowledge = "published",
): Promise<PlaygroundTurnResponse> {
  return api<PlaygroundTurnResponse>(
    `tenants/${tenantId}/bots/${botId}/playground/messages`,
    { method: "POST", body: { text, knowledge } },
  );
}

/** Which knowledge a playground turn answers from (staff preview of the draft). */
export type PlaygroundKnowledge = "published" | "draft";

/** The stream broke before a `done` event arrived (network, provider or
 * server error inside the stream). The caller falls back to the buffered turn. */
export class PlaygroundStreamFailure extends Error {}

export interface PlaygroundStreamHandlers {
  signal: AbortSignal;
  /** Text the model released so far (appended). */
  onDelta: (text: string) => void;
  /** The canned refusal replaces any model text. */
  onCannotConfirm: (text: string) => void;
}

/**
 * One playground turn over the staff SSE route (the website widget's stream
 * with the same reconciliation). Resolves with the authoritative `done`
 * payload. HTTP refusals (403/404/422/503...) throw ApiError exactly like the
 * buffered call; anything that breaks mid-stream throws PlaygroundStreamFailure.
 * An aborted signal rejects with its AbortError; the server then persists nothing.
 */
export async function playgroundTurnStream(
  tenantId: string,
  botId: string,
  text: string,
  handlers: PlaygroundStreamHandlers,
  knowledge: PlaygroundKnowledge = "published",
): Promise<PlaygroundTurnResponse> {
  const response = await fetch(
    `/api/v1/tenants/${tenantId}/bots/${botId}/playground/messages/stream`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json", ...csrfHeader() },
      credentials: "same-origin",
      body: JSON.stringify({ text, knowledge }),
      signal: handlers.signal,
    },
  );
  rememberCsrfFrom(response.headers);
  if (!response.ok || !response.body) {
    let error:
      { code?: string; message?: string; request_id?: string } | undefined;
    try {
      error = ((await response.json()) as { error?: typeof error }).error;
    } catch {
      error = undefined;
    }
    if (response.ok) throw new PlaygroundStreamFailure("No stream body.");
    throw new ApiError(
      error?.code ?? "UNKNOWN_ERROR",
      response.status,
      error?.message ?? `Request failed (${response.status}).`,
      error?.request_id,
      [],
    );
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let done: PlaygroundTurnResponse | null = null;
  try {
    for (;;) {
      const chunk = await reader.read();
      if (chunk.done) break;
      buffer += decoder.decode(chunk.value, { stream: true });
      let boundary = buffer.indexOf("\n\n");
      while (boundary !== -1) {
        const block = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        boundary = buffer.indexOf("\n\n");
        let event = "message";
        const data: string[] = [];
        for (const line of block.split("\n")) {
          if (line.startsWith("event:")) event = line.slice(6).trim();
          else if (line.startsWith("data:"))
            data.push(line.slice(5).trimStart());
        }
        if (data.length === 0) continue; // comment / keep-alive
        const payload = JSON.parse(data.join("\n")) as Record<string, unknown>;
        if (event === "delta") handlers.onDelta(String(payload.text ?? ""));
        else if (event === "cannot_confirm")
          handlers.onCannotConfirm(String(payload.text ?? ""));
        else if (event === "done")
          done = payload as unknown as PlaygroundTurnResponse;
        else if (event === "error")
          throw new PlaygroundStreamFailure(
            String(payload.message ?? "Stream error."),
          );
      }
    }
  } catch (caught) {
    if (handlers.signal.aborted || caught instanceof PlaygroundStreamFailure)
      throw caught;
    throw new PlaygroundStreamFailure(
      caught instanceof Error ? caught.message : "The stream failed.",
    );
  }
  if (!done) throw new PlaygroundStreamFailure("The stream ended early.");
  return done;
}

export async function playgroundNewSession(
  tenantId: string,
  botId: string,
): Promise<PlaygroundConversation> {
  return api<PlaygroundConversation>(
    `tenants/${tenantId}/bots/${botId}/playground/conversation/new`,
    { method: "POST" },
  );
}

export interface PlaygroundConversation {
  conversation_id: string;
  message_count: number;
  messages: PlaygroundMessage[];
}

export interface ProviderAttempt {
  attempt: number;
  model: string;
  /** ok | failed | blocked | unusable | timeout | network | budget_exhausted */
  outcome: string;
  http_status: number | null;
  error_code: string | null;
  finish_reason: string | null;
  /** ok | empty | not_json | truncated | bad_envelope (200 responses only). */
  content: string | null;
  compat_retry: boolean;
}

export interface ProviderError {
  status: number | string | null;
  model: string | null;
  http_status?: number | null;
  error_code?: string | null;
  finish_reason?: string | null;
  content?: string | null;
  attempts?: ProviderAttempt[];
}

export interface RagTrace {
  message_id: string;
  created_at: string;
  trace: {
    retrieval_mode: string;
    gate: string;
    rewrite_used: boolean;
    model: string | null;
    tokens: Record<string, number> | null;
    cost_usd: string | null;
    /** Present when the provider call failed: status, the last attempt's model,
     * HTTP status and sanitized error code, plus one record per model tried. */
    provider_error?: ProviderError;
    degradation_reason?: string | null;
    streamed?: boolean;
    stream_mode?: string;
    time_to_first_token_ms?: number | null;
    stream_invalid_reason?: string | null;
    prompt_version?: string;
    history_count?: number;
    history_skipped_count?: number;
    parsed_ok?: boolean;
    /** Why a model reply was unusable: parse_failed | no_valid_source | post_check_rejected. */
    invalid_output_reason?: string;
    model_can_answer?: boolean | null;
    model_source_count?: number;
    kept_source_count?: number;
    reconciled?: boolean;
    revision_id?: string | null;
    /** "draft" when a staff playground turn answered from draft knowledge. */
    revision_kind?: "published" | "draft";
    tier?: string | null;
    generation_provider?: string | null;
    applied_language?: string | null;
    retrieval_query?: string | null;
    fallback_query?: string | null;
    rewrite_text?: string | null;
    handoff_reason?: string | null;
    skipped_steps?: string[];
    /** Top candidates the gate rejected when no evidence reached the model. */
    rejected_candidates?: {
      document_title: string;
      chunk_id: string;
      locator: string;
      vector_similarity: number | null;
      fts_match: number;
      rrf_score: number;
      reason: string;
    }[];
    /** Which gate rule failed for a refused turn and how near the leader came. */
    refusal_diagnosis?: {
      outcome: "no_candidates" | "gate_rejected_all";
      candidates: number;
      failed_rules: string[];
      rule_counts: Record<string, number>;
      nearest: {
        document_title: string;
        locator: string;
        cosine: number | null;
        cosine_floor?: number | null;
        fts_match: number;
        fts_minimum?: number;
        matched_terms: number;
        required_terms?: number;
        failed_rules?: string[];
      } | null;
      best: {
        cosine: number | null;
        fts_match: number;
        matched_terms: number;
      } | null;
    } | null;
    chunks: {
      chunk_id: string;
      title: string;
      locator: string;
      vector_similarity: number | null;
      fts_match: number;
      accepted: boolean;
      query_terms?: string[];
      matched_terms?: string[];
      matched_term_count?: number;
      query_term_count?: number;
      gate?: {
        passed: boolean;
        accepted_by: string | null;
        reason: string;
        cosine: {
          value: number | null;
          floor: number | null;
          passed: boolean | null;
        };
        terms: { matched: number; required: number; passed: boolean };
        fts: { value: number; minimum: number; passed: boolean };
        top_result: boolean | null;
      };
    }[];
  };
}

export async function ragTraces(
  tenantId: string,
  botId: string,
): Promise<RagTrace[]> {
  const result = await api<{ traces: RagTrace[] }>(
    `tenants/${tenantId}/bots/${botId}/rag/traces`,
  );
  return result.traces;
}

export const RAG_LIMIT_NAMES = [
  "documents",
  "chunks",
  "storage_bytes",
  "monthly_messages",
  "monthly_tokens",
  "monthly_embedding_tokens",
  "monthly_ocr_pages",
] as const;
export type RagLimitName = (typeof RAG_LIMIT_NAMES)[number];
export type RagLimits = Partial<Record<RagLimitName, number | null>>;
export interface RagCost {
  channel: string;
  model: string;
  event_type: string;
  events: number;
  measured_tokens: number;
  reserved_or_accounted_tokens: number;
  cost_usd: string;
  unmeasured_events: number;
}
export async function ragLimits(
  tenantId: string,
  botId: string,
): Promise<{
  limits: RagLimits;
  effective_limits: RagLimits;
  usage: Record<string, number>;
}> {
  return api(`tenants/${tenantId}/bots/${botId}/rag`);
}
export async function patchRagLimits(
  tenantId: string,
  botId: string,
  limits: RagLimits | null,
): Promise<void> {
  await api(`tenants/${tenantId}/bots/${botId}/rag`, {
    method: "PATCH",
    body: { limits },
  });
}
export type RagTier = "standard" | "premium";
export interface TierTarget {
  provider: string;
  model: string | null;
}
export interface RagStatus {
  retrieval_mode: string;
  tier: RagTier;
  tier_targets: { standard: TierTarget; premium: TierTarget };
  active_embedding_model: string | null;
  embedding_ready: boolean;
  backfill: {
    id: string;
    status: string;
    done?: number;
    total?: number;
  } | null;
}
export async function ragStatus(
  tenantId: string,
  botId: string,
): Promise<RagStatus> {
  return api(`tenants/${tenantId}/bots/${botId}/rag`);
}
export async function patchRagTier(
  tenantId: string,
  botId: string,
  tier: RagTier,
): Promise<void> {
  await api(`tenants/${tenantId}/bots/${botId}/rag`, {
    method: "PATCH",
    body: { tier },
  });
}
export async function startRagBackfill(
  tenantId: string,
  botId: string,
): Promise<void> {
  await api(`tenants/${tenantId}/bots/${botId}/rag/backfill`, {
    method: "POST",
    body: {},
  });
}
export async function ragCosts(
  tenantId: string,
  botId: string,
): Promise<RagCost[]> {
  const result = await api<{ costs: RagCost[] }>(
    `tenants/${tenantId}/bots/${botId}/rag/costs`,
  );
  return result.costs;
}

export async function playgroundConversation(
  tenantId: string,
  botId: string,
): Promise<PlaygroundConversation> {
  return api<PlaygroundConversation>(
    `tenants/${tenantId}/bots/${botId}/playground/conversation`,
  );
}

export async function messageFeedback(
  tenantId: string,
  botId: string,
  messageId: string,
  rating: "up" | "down",
): Promise<void> {
  await api<unknown>(
    `tenants/${tenantId}/bots/${botId}/messages/${messageId}/feedback`,
    { method: "POST", body: { rating } },
  );
}

export interface ChangeRequest {
  id: string;
  tenant_id: string;
  requester_id: string | null;
  type: "knowledge" | "text_change" | "domain" | "delete_org" | "other";
  text: string;
  attachments: { id: string; name: string; size_bytes: number }[];
  status: "pending" | "triaged" | "in_progress" | "completed" | "rejected";
  created_at: string;
  updated_at: string;
}

export function deletionPreview(
  tenantId: string,
): Promise<{ name: string; counts: Record<string, number> }> {
  return api(`tenants/${tenantId}/data/deletion-preview`);
}

export function listChangeRequests(
  tenantId?: string,
): Promise<ChangeRequest[]> {
  return api(
    tenantId
      ? `tenants/${tenantId}/change-requests`
      : "platform/change-requests",
  );
}

export function triageChangeRequest(
  id: string,
  status: ChangeRequest["status"],
): Promise<ChangeRequest> {
  return api(`platform/change-requests/${id}`, {
    method: "PATCH",
    body: { status },
  });
}

export async function createChangeRequest(
  tenantId: string,
  type: ChangeRequest["type"],
  text: string,
  files: File[],
): Promise<ChangeRequest> {
  const form = new FormData();
  form.set("type", type);
  form.set("text", text);
  for (const file of files) form.append("files", file);
  const response = await fetch(`/api/v1/tenants/${tenantId}/change-requests`, {
    method: "POST",
    headers: csrfHeader(),
    credentials: "same-origin",
    body: form,
  });
  const payload = await response.json();
  if (!response.ok)
    throw new ApiError(
      payload.error?.code ?? "REQUEST_FAILED",
      response.status,
      payload.error?.message ?? "Request could not be saved.",
    );
  return payload as ChangeRequest;
}

export function listAssignees(tenantId: string): Promise<Member[]> {
  return api(`tenants/${tenantId}/inbox/assignees`);
}

// --- identity v2 screens (Phase 4E). Every route answers 404 while the flag is off. ----------

export async function passwordResetRequest(email: string): Promise<string> {
  const reply = await api<{ message: string }>("auth/password-reset/request", {
    method: "POST",
    body: { email },
  });
  return reply.message;
}

export async function passwordResetConfirm(
  token: string,
  newPassword: string,
): Promise<void> {
  await api<unknown>("auth/password-reset/confirm", {
    method: "POST",
    body: { token, new_password: newPassword },
  });
}

export interface MfaStatus {
  enrolled: boolean;
  pending: boolean;
  recovery_codes_remaining: number;
  required: boolean;
  available: boolean;
}
export const mfaStatus = () => api<MfaStatus>("auth/mfa");
export const mfaEnroll = () =>
  api<{ secret: string; otpauth_uri: string }>("auth/mfa/enroll", {
    method: "POST",
  });
export const mfaConfirm = (code: string) =>
  api<{ recovery_codes: string[] }>("auth/mfa/confirm", {
    method: "POST",
    body: { code },
  });

export interface SessionRow {
  id: string;
  created_at: string;
  last_seen_at: string | null;
  user_agent: string | null;
  current: boolean;
}
export const listSessions = () => api<SessionRow[]>("auth/sessions");
export const revokeOtherSessions = () =>
  api<{ revoked: number }>("auth/sessions/revoke-all", {
    method: "POST",
    body: { keep_current: true },
  });

export type OrgRoleName = "owner" | "admin" | "manager" | "agent" | "viewer";
export interface TeamMember {
  user_id: string;
  email: string;
  role: OrgRoleName;
  status: string;
  location_scope: string;
  location_ids: string[];
  joined_at: string;
}
export const teamMembers = (tenantId: string) =>
  api<TeamMember[]>(`tenants/${tenantId}/team/members`);
export const teamInvite = (
  tenantId: string,
  email: string,
  role: OrgRoleName,
) =>
  api<{ message: string; link_path: string | null }>(
    `tenants/${tenantId}/team/invitations`,
    { method: "POST", body: { email, role } },
  );
export const teamChangeRole = (
  tenantId: string,
  userId: string,
  role: OrgRoleName,
) =>
  api<TeamMember>(`tenants/${tenantId}/team/members/${userId}`, {
    method: "PATCH",
    body: { role },
  });
export const teamDeactivate = (tenantId: string, userId: string) =>
  api<void>(`tenants/${tenantId}/team/members/${userId}`, {
    method: "DELETE",
  });
export const teamResetMfa = (tenantId: string, userId: string) =>
  api<void>(`tenants/${tenantId}/team/members/${userId}/mfa-reset`, {
    method: "POST",
  });
export const acceptInviteNewAccount = (token: string, password: string) =>
  api<Me>("invitations/accept-new", {
    method: "POST",
    body: { token, password },
  });

// --- W1: email verification and setup wizard -------------------------------

export function verifyEmail(
  token: string,
): Promise<{ email_verified: boolean }> {
  return api("auth/verify-email", { method: "POST", body: { token } });
}

export function resendVerification(): Promise<{ message: string }> {
  return api("auth/verify-email/resend", { method: "POST", body: {} });
}

export type SetupStepKey =
  "profile" | "channels" | "documents" | "bot" | "test";
/** Screen checklist items derived by the API, on top of the five steps. */
export type SetupCheckKey =
  | "channel_whatsapp"
  | "channel_facebook"
  | "channel_instagram"
  | "tone"
  | "appearance"
  | "domain"
  | "website_chat"
  | "automation_created"
  | "automation_on"
  | "automation_ran";
export type SetupLock =
  "workspace_pending" | "not_available_yet" | "email_unverified";
export interface SetupStep {
  key: SetupStepKey;
  status: "done" | "todo" | "skipped";
  lock: SetupLock | null;
}
export interface SetupState {
  enabled: boolean;
  dismissed: boolean;
  completed: boolean;
  email: { verified: boolean; required: boolean };
  steps: SetupStep[];
  progress: { done: number; total: number };
  bot_id?: string | null;
  checks?: Record<SetupCheckKey, boolean>;
  skipped_items?: SetupCheckKey[];
}

export function setupState(tenantId: string): Promise<SetupState> {
  return api(`onboarding/${tenantId}`);
}
export function setupSkip(
  tenantId: string,
  step: SetupStepKey | SetupCheckKey,
): Promise<SetupState> {
  return api(`onboarding/${tenantId}/steps/${step}/skip`, {
    method: "POST",
    body: {},
  });
}
export function setupUnskip(
  tenantId: string,
  step: SetupStepKey | SetupCheckKey,
): Promise<SetupState> {
  return api(`onboarding/${tenantId}/steps/${step}/skip`, { method: "DELETE" });
}
export function setupDismiss(tenantId: string): Promise<SetupState> {
  return api(`onboarding/${tenantId}/dismiss`, { method: "POST", body: {} });
}
export function setupReopen(tenantId: string): Promise<SetupState> {
  return api(`onboarding/${tenantId}/reopen`, { method: "POST", body: {} });
}

/** Whether the Assistant is turned on for this person in this organization (off = 404). */
export async function assistantEnabled(tenantId: string): Promise<boolean> {
  const status = await api<{ enabled?: boolean }>(
    `assistant/${tenantId}/status`,
  );
  return status?.enabled === true;
}
