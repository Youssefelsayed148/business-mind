import { Card, CardContent } from "@/components/ui/card";
import type { ChannelBreakdownRow } from "@/lib/api";
import { ChannelPill } from "@/lib/channel-icon";
import {
  channelChartColor,
  formatCount,
  formatDuration,
  formatPercent,
} from "@/lib/charts";

/** One card per channel: how much it brought and how those conversations went. */
export function ChannelSummaryCards({
  rows,
  total,
}: {
  rows: ReadonlyArray<ChannelBreakdownRow>;
  /** Conversations of all channels, for each card's share. */
  total: number;
}) {
  if (!rows.length) return null;
  return (
    <ul
      data-slot="channel-summaries"
      data-testid="channel-summaries"
      aria-label="Summary per channel"
      className="m-0 grid list-none grid-cols-[repeat(auto-fill,minmax(14rem,1fr))] gap-3 p-0"
    >
      {[...rows]
        .sort((a, b) => b.conversations - a.conversations)
        .map((row) => {
          const share = total > 0 ? row.conversations / total : 0;
          const facts = [
            ["Handed to a person", formatPercent(row.handoff_rate)],
            ["Resolved", formatPercent(row.resolved_rate)],
            ["First reply", formatDuration(row.median_first_response_seconds)],
            ["Unanswered", formatCount(row.unanswered_questions)],
          ];
          return (
            <li
              key={row.channel}
              data-slot="channel-summary"
              data-channel={row.channel}
            >
              <Card size="sm" className="h-full">
                <CardContent className="flex flex-col gap-3">
                  <div className="flex items-center justify-between gap-2">
                    <ChannelPill
                      channel={
                        row.channel === "facebook" ? "messenger" : row.channel
                      }
                    />
                    <span className="text-xs text-muted-foreground">
                      {formatPercent(share)} of all
                    </span>
                  </div>
                  <div className="flex items-baseline gap-2">
                    <strong className="text-2xl font-medium tabular-nums">
                      {formatCount(row.conversations)}
                    </strong>
                    <span className="text-xs text-muted-foreground">
                      conversations
                    </span>
                  </div>
                  <span
                    aria-hidden="true"
                    className="block h-1.5 overflow-hidden rounded-full bg-muted"
                  >
                    <span
                      className="block h-full rounded-full"
                      style={{
                        inlineSize: `${Math.round(share * 100)}%`,
                        background: `var(--chart-${channelChartColor(row.channel)})`,
                      }}
                    />
                  </span>
                  <dl className="m-0 grid grid-cols-2 gap-x-3 gap-y-2">
                    {facts.map(([label, value]) => (
                      <div key={label}>
                        <dt className="text-xs text-muted-foreground">
                          {label}
                        </dt>
                        <dd className="m-0 font-medium tabular-nums">{value}</dd>
                      </div>
                    ))}
                  </dl>
                </CardContent>
              </Card>
            </li>
          );
        })}
    </ul>
  );
}
