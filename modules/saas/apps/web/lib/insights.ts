/** P6-05b shared channel/insights helpers (pure functions, unit-tested). */

export const CHANNEL_VALUES = [
  "website",
  "instagram",
  "whatsapp",
  "messenger",
] as const;

export type ChannelValue = (typeof CHANNEL_VALUES)[number];

/** The channel dropdown used by the inbox and contacts filters. */
export function channelOptions(
  includeWebsite = true,
): Array<{ value: string; label: string }> {
  const options = [{ value: "", label: "All" }];
  for (const value of CHANNEL_VALUES) {
    if (value === "website" && !includeWebsite) continue;
    options.push({ value, label: humanChannel(value) });
  }
  return options;
}

export function humanChannel(channel: string): string {
  switch (channel) {
    case "whatsapp":
      return "WhatsApp";
    case "messenger":
      return "Messenger";
    case "instagram":
      return "Instagram";
    case "website":
      return "Website";
    default:
      return channel;
  }
}

/** Row label for a conversation channel with its connection (P6-05b).
 *
 * Website rows (and channel rows without a connection name) stay unchanged,
 * so a website-only tenant's inbox looks exactly as before P6-05b. */
export function connectionSuffix(
  channel: string,
  connectionName?: string | null,
): string | null {
  if (channel === "website" || !connectionName?.trim()) return null;
  return connectionName.trim();
}

export function formatRate(rate: number | null | undefined): string {
  if (rate === null || rate === undefined) return "—";
  return `${(rate * 100).toFixed(1)}%`;
}

export function formatMedian(
  seconds: number | null | undefined,
): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
  return `${(seconds / 3600).toFixed(1)} h`;
}

/** Campaign rows sorted by conversations then name (measured order preserved). */
export function sortedCampaigns(
  byCampaign: Record<string, number>,
): Array<{ campaign: string; conversations: number }> {
  return Object.entries(byCampaign)
    .map(([campaign, conversations]) => ({ campaign, conversations }))
    .sort(
      (a, b) => b.conversations - a.conversations || a.campaign.localeCompare(b.campaign),
    );
}

export type ChannelStats = {
  channel: string;
  conversations: number;
  handoff_count: number;
  handoff_rate: number | null;
  unanswered_questions: number;
  median_first_response_seconds: number | null;
};

/** A rate from fewer conversations than this says too little to compare. */
const MIN_RATE_SAMPLE = 5;

/** Short sentences from the measured per-channel numbers. Rules only, no AI. */
export function channelInsights(
  rows: ReadonlyArray<ChannelStats>,
  formatSeconds: (seconds: number) => string,
): string[] {
  const active = rows.filter((row) => row.conversations > 0);
  if (!active.length) return [];
  const total = active.reduce((sum, row) => sum + row.conversations, 0);
  const share = (part: number, whole: number) =>
    `${Math.round((part / whole) * 100)}%`;
  const top = <Row>(list: Row[], value: (row: Row) => number) =>
    [...list].sort((a, b) => value(b) - value(a))[0];
  const lines: string[] = [];

  const busiest = top(active, (row) => row.conversations);
  lines.push(
    active.length === 1
      ? `All ${total} conversations came from ${humanChannel(busiest.channel)}.`
      : `${humanChannel(busiest.channel)} brought the most conversations: ${busiest.conversations} of ${total} (${share(busiest.conversations, total)}).`,
  );

  const comparable = active.filter(
    (row) => row.conversations >= MIN_RATE_SAMPLE,
  );
  if (comparable.length >= 2) {
    const row = top(comparable, (item) => item.handoff_rate ?? 0);
    if (row.handoff_count > 0)
      lines.push(
        `${humanChannel(row.channel)} needs a person most often: ${row.handoff_count} of ${row.conversations} (${share(row.handoff_count, row.conversations)}).`,
      );
  }

  const timed = active.filter(
    (row) => row.median_first_response_seconds != null,
  );
  if (timed.length >= 2) {
    const row = top(timed, (item) => item.median_first_response_seconds ?? 0);
    lines.push(
      `${humanChannel(row.channel)} has the slowest first reply: ${formatSeconds(row.median_first_response_seconds ?? 0)} (median).`,
    );
  }

  const gaps = top(active, (row) => row.unanswered_questions);
  if (gaps.unanswered_questions > 0)
    lines.push(
      `${humanChannel(gaps.channel)} has the most unanswered questions: ${gaps.unanswered_questions}.`,
    );
  return lines;
}
