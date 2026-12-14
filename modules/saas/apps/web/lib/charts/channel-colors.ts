import type { ChartColor } from "./types";

/** One fixed chart colour per channel, so a channel looks the same on every screen. */
const CHANNEL_CHART_COLOR: Record<string, ChartColor> = {
  whatsapp: 2,
  messenger: 1,
  facebook: 1,
  instagram: 4,
  website: 5,
};

export function channelChartColor(channel?: string | null): ChartColor {
  return CHANNEL_CHART_COLOR[(channel ?? "").toLowerCase().trim()] ?? 6;
}

/** Outcomes and totals keep their own colours so they are not read as a channel. */
export const OUTCOME_CHART_COLOR = {
  resolved: 7,
  open: 3,
  handoffs: 3,
  total: 8,
} as const satisfies Record<string, ChartColor>;
