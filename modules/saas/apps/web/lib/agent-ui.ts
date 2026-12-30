/**
 * Pure helpers for the v2 agent screens (docs/V2-AGENT-DESIGN.md sections 4, 5, 7.6).
 * No imports, so the unit test can load this file on its own. Display only: the API checks
 * every setting, tool, limit and decision again.
 */

export type Autonomy = "shadow" | "supervised" | "autonomous";

export interface CatalogTool {
  name: string;
  tier: string;
  verify: string;
  needs_store: boolean;
  always_on: boolean;
}

export const AUTONOMY_OPTIONS: readonly {
  value: Autonomy;
  label: string;
  explain: string;
}[] = [
  {
    value: "shadow",
    label: "Shadow",
    explain:
      "The agent only drafts. Customers keep getting today's answers; your team sees the draft and the steps.",
  },
  {
    value: "supervised",
    label: "Supervised",
    explain:
      "The agent answers customers. Anything that changes an order waits until a person approves it under Actions.",
  },
  {
    value: "autonomous",
    label: "Autonomous",
    explain:
      "The agent answers and completes confirmed requests by itself, within the limits below.",
  },
];

/** Tier order and plain names; unknown tiers go last under their own name. */
const TIER_ORDER = ["read", "identity", "control", "write_low", "write"];
const TIER_LABEL: Record<string, { title: string; hint: string }> = {
  read: {
    title: "Look things up",
    hint: "Read-only: answers from your knowledge, products, orders and tickets.",
  },
  identity: {
    title: "Check who the customer is",
    hint: "Needed before the agent shows a customer their own orders.",
  },
  control: { title: "Control", hint: "Hand the conversation to a person." },
  write_low: {
    title: "Tickets and notes",
    hint: "Opens tickets and adds notes in Business Mind. Nothing in your store changes.",
  },
  write: {
    title: "Changes in your store",
    hint: "Orders, cancellations, address changes and refund requests. The customer always confirms first.",
  },
};

export function tierLabel(tier: string): { title: string; hint: string } {
  return TIER_LABEL[tier] ?? { title: humanize(tier), hint: "" };
}

const TOOL_LABEL: Record<string, string> = {
  search_knowledge: "Search your knowledge",
  handover: "Hand over to a person",
  search_products: "Search products",
  get_product: "Product details",
  find_my_orders: "Find the customer's orders",
  get_order: "Order details",
  verify_customer: "Verify the customer",
  send_verification_code: "Send a verification code",
  check_verification_code: "Check a verification code",
  create_ticket: "Open a ticket",
  get_ticket: "Ticket status",
  add_ticket_note: "Add a note to a ticket",
  place_order: "Place an order",
  cancel_order: "Cancel an order",
  change_address: "Change the delivery address",
  request_refund: "Request a refund (a person decides)",
};

export function toolLabel(name: string): string {
  return TOOL_LABEL[name] ?? humanize(name);
}

export function humanize(value: string): string {
  const text = value.replace(/_/g, " ").trim();
  return text ? text[0].toUpperCase() + text.slice(1) : "";
}

/** Catalog grouped by tier, in a stable order. */
export function groupByTier(
  catalog: readonly CatalogTool[],
): { tier: string; tools: CatalogTool[] }[] {
  const groups = new Map<string, CatalogTool[]>();
  for (const tool of catalog) {
    const list = groups.get(tool.tier) ?? [];
    list.push(tool);
    groups.set(tool.tier, list);
  }
  const rank = (tier: string) => {
    const at = TIER_ORDER.indexOf(tier);
    return at === -1 ? TIER_ORDER.length : at;
  };
  return [...groups.entries()]
    .sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]))
    .map(([tier, tools]) => ({ tier, tools }));
}

/** Whether a tool's switch can be changed, and why not. */
export function toolLock(
  tool: CatalogTool,
  storeConnected: boolean,
): { locked: boolean; reason: string } {
  if (tool.always_on)
    return { locked: true, reason: "Always on: the agent needs it." };
  if (tool.needs_store && !storeConnected)
    return { locked: true, reason: "Connect a store first (Store tab)." };
  return { locked: false, reason: "" };
}

/** Tools to send in PUT settings: switched-on tools that are not always on. */
export function toolsToSave(
  catalog: readonly CatalogTool[],
  enabled: ReadonlySet<string>,
): string[] {
  return catalog
    .filter((tool) => !tool.always_on && enabled.has(tool.name))
    .map((tool) => tool.name)
    .sort();
}

export const LIMIT_MAX = 10_000_000;

export const LIMIT_LABEL: Record<string, { label: string; hint: string }> = {
  max_order_value: {
    label: "Largest order value",
    hint: "In your store's currency. Bigger orders go to a person.",
  },
  max_items: {
    label: "Most items in one order",
    hint: "Orders with more items go to a person.",
  },
  cancel_window_hours: {
    label: "Cancel window (hours)",
    hint: "The agent may cancel only within this many hours after the order.",
  },
  orders_per_contact_day: {
    label: "Orders per customer per day",
    hint: "Protects against abuse.",
  },
};

export function limitLabel(key: string): { label: string; hint: string } {
  return LIMIT_LABEL[key] ?? { label: humanize(key), hint: "" };
}

/**
 * Parse the limit fields. Empty means "no limit" (the key is left out). Returns the limits
 * to save, or the first key with an invalid value.
 */
export function parseLimits(
  keys: readonly string[],
  values: Readonly<Record<string, string>>,
): { ok: true; limits: Record<string, number> } | { ok: false; key: string } {
  const limits: Record<string, number> = {};
  for (const key of keys) {
    const raw = (values[key] ?? "").trim();
    if (raw === "") continue;
    if (!/^\d+$/.test(raw)) return { ok: false, key };
    const value = Number(raw);
    if (!Number.isSafeInteger(value) || value > LIMIT_MAX)
      return { ok: false, key };
    limits[key] = value;
  }
  return { ok: true, limits };
}

export const NOTE_AUTHOR_LABEL: Record<string, string> = {
  customer: "Customer",
  agent_ai: "AI agent",
  staff: "Staff",
  system: "System",
};

export function noteAuthorLabel(type: string): string {
  return NOTE_AUTHOR_LABEL[type] ?? humanize(type);
}

/** Badge tone per value, in the shared status colours (lib/ui.tsx StatusTone). */
export type Tone =
  "neutral" | "success" | "warning" | "danger" | "info" | "human" | "draft";

const TONE: Record<string, Tone> = {
  // actions
  proposed: "draft",
  confirmed: "human",
  running: "info",
  done: "success",
  failed: "danger",
  expired: "neutral",
  unknown: "warning",
  // tickets
  open: "info",
  pending: "warning",
  resolved: "success",
  closed: "neutral",
  // refund requests
  requested: "human",
  approved: "success",
  rejected: "danger",
  cancelled: "neutral",
  // notes
  customer: "neutral",
  agent_ai: "info",
  staff: "human",
  system: "neutral",
  // priorities
  low: "neutral",
  normal: "neutral",
  high: "warning",
  urgent: "danger",
  // turns
  reply: "success",
  handover: "human",
  shadow: "draft",
  supervised: "info",
  autonomous: "success",
};

export function toneFor(value: string): Tone {
  return TONE[value] ?? "neutral";
}

export const ACTION_STATUSES = [
  "proposed",
  "confirmed",
  "running",
  "done",
  "failed",
  "expired",
  "unknown",
] as const;
export const TICKET_STATUSES = [
  "open",
  "pending",
  "resolved",
  "closed",
] as const;
export const TICKET_PRIORITIES = ["low", "normal", "high", "urgent"] as const;
export const REFUND_STATUSES = [
  "requested",
  "approved",
  "rejected",
  "cancelled",
] as const;

/** One step of an agent turn as the API stores it (app/agent/loop.py). */
export interface TurnStep {
  step?: string;
  tool?: string | null;
  outcome?: string | null;
  summary?: string | null;
  reason?: string | null;
  detail?: string | null;
}

/** One plain-text line per step; never HTML. */
export function describeStep(step: TurnStep): string {
  const kind = String(step.step ?? "step");
  if (kind === "tool") {
    const parts = [toolLabel(String(step.tool ?? "unknown"))];
    if (step.outcome) parts.push(humanize(String(step.outcome)));
    return parts.join(": ");
  }
  if (kind === "handover")
    return `Handed over${step.reason ? `: ${humanize(String(step.reason))}` : ""}`;
  if (kind === "reply") return "Wrote a reply";
  if (kind === "reply_blocked")
    return `Reply blocked${step.reason ? `: ${humanize(String(step.reason))}` : ""}`;
  if (kind === "invalid") return "Invalid step (ignored)";
  return humanize(kind);
}

/** Store GET answer: `connected` when the API sends it, else the presence of a kind. */
export function storeIsConnected(
  store: { connected?: boolean; kind?: string | null } | null,
): boolean {
  if (!store) return false;
  if (typeof store.connected === "boolean") return store.connected;
  return Boolean(store.kind);
}

const STORE_CODE: Record<string, string> = {
  AUTH: "The store refused the token or key. Check it and connect again.",
  TIMEOUT: "The store did not answer in time. Try again later.",
  UNAVAILABLE: "The store is not reachable right now.",
  STORE_KEYS_MISSING:
    "Store connections are not set up on this server yet. Ask Business Mind support.",
  RATE_LIMITED: "The store asked us to slow down. Try again in a minute.",
  BAD_RESPONSE: "The store answered in a way we could not read.",
  BAD_REQUEST: "The store did not accept the request.",
  BLOCKED_ADDRESS:
    "The store address is not allowed (it must be a public https address).",
};

export function storeCodeMessage(code: string | null | undefined): string {
  if (!code) return "";
  return STORE_CODE[code] ?? `The store answered with an error (${code}).`;
}
