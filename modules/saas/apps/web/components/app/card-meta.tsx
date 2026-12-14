import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { ChannelPill } from "@/lib/channel-icon";

/**
 * The line under a card title: which channels the numbers cover, over what time, and what
 * they mean. `channel` shows that channel's pill; otherwise `scope` is written out.
 */
export function CardMeta({
  channel,
  scope = "All channels",
  period,
  children,
}: {
  channel?: string;
  scope?: string;
  period?: string;
  children?: ReactNode;
}) {
  return (
    <div
      data-slot="card-meta"
      className="mb-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground"
    >
      {channel ? (
        <ChannelPill channel={channel} />
      ) : (
        <Badge variant="outline">{scope}</Badge>
      )}
      {period && <Badge variant="secondary">{period}</Badge>}
      {children && <span>{children}</span>}
    </div>
  );
}
