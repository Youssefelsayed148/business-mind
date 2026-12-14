import { ChannelPill } from "@/lib/channel-icon";
import { humanLabel } from "@/lib/labels";

/** Values ChannelPill can draw; anything else is shown as a plain badge. */
const KNOWN: Record<string, string> = {
  whatsapp: "whatsapp",
  messenger: "messenger",
  facebook: "messenger",
  instagram: "instagram",
  website: "website",
};

export function ChannelBadges({
  channels,
}: {
  channels: ReadonlyArray<string>;
}) {
  return (
    <span className="flex flex-wrap gap-1">
      {channels.map((value) =>
        KNOWN[value] ? (
          <ChannelPill key={value} channel={KNOWN[value]} />
        ) : (
          <span key={value} className="badge">
            {humanLabel(value)}
          </span>
        ),
      )}
    </span>
  );
}
