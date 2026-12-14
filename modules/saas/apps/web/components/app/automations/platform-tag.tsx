import type { AutomationPlatform } from "@/lib/meta/automations";
import { ChannelIcon } from "@/lib/channel-icon";
import { channelChartColor } from "@/lib/charts";

export const PLATFORM_LABEL: Record<string, string> = {
  facebook: "Facebook",
  instagram: "Instagram",
};

/** Facebook comment automations answer in Messenger, so they use its mark. */
function iconChannel(platform: AutomationPlatform): string {
  return platform === "facebook" ? "messenger" : platform;
}

/** The platform's mark in its channel colour (the same colour as in the charts). */
export function PlatformIcon({ platform }: { platform: AutomationPlatform }) {
  return (
    <span
      aria-hidden="true"
      className="grid size-9 shrink-0 place-items-center rounded-lg border border-border"
      style={{ color: `var(--chart-${channelChartColor(platform)})` }}
    >
      <ChannelIcon channel={iconChannel(platform)} size={18} />
    </span>
  );
}
