const labelMap: Record<string, string> = {
  active: "Active",
  draft: "Draft",
  paused: "Paused",
  archived: "Archived",
  connected: "Connected",
  disconnected: "Disconnected",
  inactive: "Inactive",
  token_expired: "Token expired",
  expiring_soon: "Expiring soon",
  reconnect_required: "Reconnect required",
  sent: "Sent",
  failed: "Failed",
  expired: "Expired",
  skipped: "Cooldown",
  queued: "Queued",
  pending: "Pending",
  new: "New",
  instant: "Instant",
  follow_prompt: "Follow prompt",
  contains: "Contains",
  exact: "Exact",
  starts_with: "Starts with",
  final_delivery: "Final delivery",
  follow_prompt_message: "Follow prompt",
  bot_active: "Bot active",
  handed_off: "Handed off",
  closed: "Closed",
  ai_conversation: "AI reply",
  received: "Received",
  // WhatsApp campaigns, recipients, templates and consent (values from the backend check constraints)
  scheduled: "Scheduled",
  running: "Running",
  completed: "Completed",
  cancelled: "Cancelled",
  sending: "Sending",
  delivered: "Delivered",
  read: "Read",
  skipped_no_consent: "Skipped · no consent",
  skipped_opted_out: "Skipped · opted out",
  skipped_not_eligible: "Skipped · not eligible",
  approved: "Approved",
  rejected: "Rejected",
  disabled: "Disabled",
  deleted: "Deleted",
  opted_in: "Opted in",
  opted_out: "Opted out",
  unknown: "Unknown",
};

/*
 * Colour means one thing everywhere, so a glance is enough:
 *   green   healthy / done            (active, sent, received)
 *   blue    in motion / automated     (queued, pending, new, bot active, AI reply)
 *   amber   needs attention soon      (paused, cooldown, expiring)
 *   red     broken / failed           (failed, expired, reconnect required)
 *   violet  a person is involved      (handed off)
 *   grey    finished or inert         (archived, closed); outline = not started (draft)
 * Every status badge has the same shape and size (22px pill, 12px text, dot).
 */
type Tone = "success" | "info" | "warning" | "danger" | "human" | "muted" | "outline";

const tones: Record<Tone, { pill: string; dot: string }> = {
  success: { pill: "bg-emerald-50 text-emerald-700", dot: "bg-emerald-500" },
  info: { pill: "bg-brand-50 text-brand-700", dot: "bg-brand-500" },
  warning: { pill: "bg-amber-50 text-amber-800", dot: "bg-amber-500" },
  danger: { pill: "bg-red-50 text-red-700", dot: "bg-red-500" },
  human: { pill: "bg-violet-50 text-violet-700", dot: "bg-violet-500" },
  muted: { pill: "bg-surface-3 text-muted", dot: "bg-slate-400" },
  outline: { pill: "border border-dashed border-line-strong text-muted", dot: "bg-slate-400" },
};

const toneMap: Record<string, Tone> = {
  active: "success",
  sent: "success",
  received: "success",
  connected: "success",
  new: "info",
  queued: "info",
  pending: "info",
  info: "info",
  bot_active: "info",
  ai_conversation: "info",
  paused: "warning",
  skipped: "warning",
  expiring_soon: "warning",
  disconnected: "warning",
  inactive: "warning",
  warning: "warning",
  failed: "danger",
  reconnect_required: "danger",
  expired: "danger",
  token_expired: "danger",
  error: "danger",
  handed_off: "human",
  archived: "muted",
  closed: "muted",
  draft: "outline",
  // WhatsApp
  scheduled: "info",
  running: "info",
  sending: "info",
  completed: "success",
  delivered: "success",
  read: "success",
  approved: "success",
  opted_in: "success",
  rejected: "danger",
  opted_out: "danger",
  skipped_no_consent: "warning",
  skipped_opted_out: "warning",
  skipped_not_eligible: "warning",
  cancelled: "muted",
  disabled: "muted",
  deleted: "muted",
  unknown: "muted",
};

/* Configuration values render as Tags (tinted, no dot) in the same colours the Tag component uses. */
const configTone: Record<string, string> = {
  instant: "bg-teal-50 text-teal-700",
  final_delivery: "bg-teal-50 text-teal-700",
  follow_prompt: "bg-indigo-50 text-indigo-700",
  follow_prompt_message: "bg-indigo-50 text-indigo-700",
  contains: "bg-surface-3 text-body",
  exact: "bg-surface-3 text-body",
  starts_with: "bg-surface-3 text-body",
};

/* Values that describe a configuration, not a state: no status dot. */
const noDot = new Set(["instant", "follow_prompt", "contains", "exact", "starts_with", "final_delivery", "follow_prompt_message"]);

export function statusLabel(value?: string | null) {
  if (!value) return "Unknown";
  const fallback = value.replaceAll("_", " ");
  return labelMap[value] || fallback.charAt(0).toUpperCase() + fallback.slice(1);
}

export function Badge({ value }: { value?: string | null }) {
  // Counts (e.g. "12") are numbers, not states: a neutral pill with no dot.
  if (value && /^\d+$/.test(value)) {
    return <span className="tabular inline-flex h-[22px] items-center whitespace-nowrap rounded-md bg-surface-3 px-2 text-xs font-medium text-body">{value}</span>;
  }
  if (value && configTone[value]) {
    return <span className={`inline-flex h-[22px] items-center whitespace-nowrap rounded-md px-2 text-xs font-medium ${configTone[value]}`}>{statusLabel(value)}</span>;
  }
  const tone = tones[(value && toneMap[value]) || "muted"];
  const showDot = !!value && !noDot.has(value);
  return (
    <span className={`inline-flex h-[22px] items-center gap-1.5 whitespace-nowrap rounded-md px-2 text-xs font-medium ${tone.pill}`}>
      {showDot ? <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${tone.dot}`} /> : null}
      {statusLabel(value)}
    </span>
  );
}
