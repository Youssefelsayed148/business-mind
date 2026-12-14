"use client";

import { useState } from "react";

import { CardMeta } from "@/components/app/card-meta";
import { Button } from "@/components/ui/button";
import type { ConversationTimeseriesDay } from "@/lib/api";
import {
  OUTCOME_CHART_COLOR,
  TrendChart,
  channelChartColor,
} from "@/lib/charts";
import { CHANNEL_VALUES, humanChannel } from "@/lib/insights";
import { Card } from "@/lib/ui";

/**
 * Conversations per day, one line per channel. "Totals" shows all channels together with
 * handoffs, and is the only view when the server sends no per-channel numbers.
 */
export function ConversationTrendCard({
  days,
}: {
  days: ReadonlyArray<ConversationTimeseriesDay>;
}) {
  const [view, setView] = useState<"channels" | "totals">("channels");
  const channels = CHANNEL_VALUES.filter((name) =>
    days.some((day) => (day.by_channel?.[name] ?? 0) > 0),
  );
  const byChannel = view === "channels" && channels.length > 0;
  const data = days.map((day): Record<string, string | number> =>
    byChannel
      ? {
          day: day.day,
          ...Object.fromEntries(
            channels.map((name) => [name, day.by_channel?.[name] ?? 0]),
          ),
        }
      : {
          day: day.day,
          conversations: day.conversations,
          handoffs: day.handoffs,
        },
  );
  return (
    <Card
      title="Conversations over time"
      actions={
        channels.length > 0 && (
          <div
            role="group"
            aria-label="Chart view"
            data-slot="chart-view"
            className="flex gap-1"
          >
            {(
              [
                ["channels", "By channel"],
                ["totals", "Totals"],
              ] as const
            ).map(([value, label]) => (
              <Button
                key={value}
                type="button"
                size="sm"
                variant={view === value ? "secondary" : "ghost"}
                aria-pressed={view === value}
                onClick={() => setView(value)}
              >
                {label}
              </Button>
            ))}
          </div>
        )
      }
    >
      <CardMeta period="Last 30 days">
        {byChannel
          ? "New conversations each day, one line per channel."
          : "New conversations each day, and how many went to a person."}
      </CardMeta>
      <TrendChart
        key={byChannel ? "channels" : "totals"}
        label="Conversations per day"
        data={data}
        xKey="day"
        variant={byChannel ? "line" : "area"}
        height={220}
        series={
          byChannel
            ? channels.map((name) => ({
                key: name,
                label: humanChannel(name),
                color: channelChartColor(name),
              }))
            : [
                {
                  key: "conversations",
                  label: "Conversations",
                  color: OUTCOME_CHART_COLOR.total,
                },
                {
                  key: "handoffs",
                  label: "Handoffs",
                  color: OUTCOME_CHART_COLOR.handoffs,
                },
              ]
        }
      />
    </Card>
  );
}
