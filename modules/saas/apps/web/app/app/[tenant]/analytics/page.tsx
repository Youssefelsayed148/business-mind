"use client";

import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import { CardMeta } from "@/components/app/card-meta";
import { ChannelSummaryCards } from "@/components/app/channel-summary-cards";
import { InsightList } from "@/components/app/insight-list";
import * as api from "@/lib/api";
import type { HandoffAnalytics } from "@/lib/api";
import {
  BarList,
  DonutChart,
  OUTCOME_CHART_COLOR,
  StackedBar,
  channelChartColor,
  countDelta,
  durationDelta,
  formatCount,
  formatDuration,
  formatPercent,
  hasChartData,
  lastDaysRange,
  rateDelta,
} from "@/lib/charts";
import { humanLabel } from "@/lib/labels";
import {
  Card,
  DataTable,
  Empty,
  Loading,
  Notice,
  PageHeader,
  StatCard,
} from "@/lib/ui";
import {
  channelInsights,
  channelOptions,
  sortedCampaigns,
} from "@/lib/insights";
import { useSession } from "@/lib/session";
import RagOperatorPanel from "@/lib/rag-operator-panel";

import "@/app/insights-screen.css";

const PERIODS = [7, 30, 90] as const;

/** Sentiment keeps colours that no channel uses. */
const SENTIMENT_COLOR = { positive: 7, neutral: 8, negative: 6 } as const;

function toItems(counts: Record<string, number> | undefined, label: boolean) {
  return Object.entries(counts ?? {})
    .map(([key, value]) => ({
      key,
      label: label ? humanLabel(key) : key,
      value: Number(value) || 0,
    }))
    .filter((item) => item.value > 0)
    .sort((a, b) => b.value - a.value);
}

export default function HandoffAnalyticsPage() {
  const { tenant: tenantId } = useParams<{ tenant: string }>();
  const { me } = useSession();
  const [days, setDays] = useState<number>(30);
  const [channel, setChannel] = useState("");
  const [result, setResult] = useState<{
    days: number;
    channel: string;
    data: HandoffAnalytics;
  } | null>(null);
  const [error, setError] = useState<{
    days: number;
    channel: string;
    message: string;
  } | null>(null);
  const range = useMemo(() => lastDaysRange(days), [days]);

  useEffect(() => {
    let cancelled = false;
    const timer = setTimeout(() => {
      api
        .handoffAnalytics(tenantId, range.from, range.to, channel || undefined)
        .then((data) => {
          if (!cancelled) setResult({ days, channel, data });
        })
        .catch((caught: unknown) => {
          if (cancelled) return;
          setError({
            days,
            channel,
            message:
              caught instanceof Error
                ? caught.message
                : "Could not load analytics.",
          });
        });
    }, 0);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [tenantId, days, range, channel]);

  const data =
    result?.days === days && result.channel === channel ? result.data : null;
  const failure =
    error?.days === days && error.channel === channel ? error.message : null;
  const total = data?.total_conversations ?? 0;
  const previous = data?.previous;
  const compare = `vs previous ${days} days`;

  const channels = toItems(data?.conversations_by_channel, true).map(
    (item) => ({ ...item, color: channelChartColor(item.key) }),
  );
  const breakdown = (data?.channel_breakdown ?? []).filter(
    (row) => row.conversations > 0,
  );
  const campaigns = sortedCampaigns(data?.conversations_by_campaign ?? {});
  const hasMessagingChannels = breakdown.some(
    (row) => row.channel !== "website",
  );
  const workload = toItems(data?.agent_workload, false);
  const sentiment = toItems(data?.sentiment_distribution, true).map((item) => ({
    ...item,
    color: SENTIMENT_COLOR[item.key as keyof typeof SENTIMENT_COLOR] ?? 8,
  }));
  // The per-channel breakdown ignores the channel filter, so narrow it here.
  const shownBreakdown = channel
    ? breakdown.filter((row) => row.channel === channel)
    : breakdown;
  const allChannelsTotal = breakdown.reduce(
    (sum, row) => sum + row.conversations,
    0,
  );
  const insights = channelInsights(breakdown, formatDuration);
  const scope = {
    channel: channel || undefined,
    period: `Last ${days} days`,
  };
  const resolved = data?.resolved_vs_open?.resolved ?? 0;
  const open = data?.resolved_vs_open?.open ?? 0;

  return (
    <main className="insights-page">
      <PageHeader
        title="Insights"
        purpose="Understand handoffs and your team’s response using measured activity."
      />
      <div className="insights-period">
        <div role="group" aria-label="Period" className="insights-period-group">
          {PERIODS.map((option) => (
            <button
              key={option}
              type="button"
              className="insights-period-btn"
              aria-pressed={days === option}
              onClick={() => setDays(option)}
            >
              {option} days
            </button>
          ))}
        </div>
        <label className="insights-channel-filter">
          <span>Channel</span>
          <select
            data-testid="insights-channel-filter"
            value={channel}
            onChange={(event) => setChannel(event.target.value)}
          >
            {channelOptions().map((option) => (
              <option key={option.value} value={option.value}>
                {option.value === "" ? "All channels" : option.label}
              </option>
            ))}
          </select>
        </label>
        <span className="insights-period-range muted" dir="ltr">
          {range.from} – {range.to}
        </span>
      </div>
      <p className="insights-lede">
        Measured from conversations created in the last {days} days
        {channel ? ` on ${humanLabel(channel)}` : ""}.
      </p>
      {failure && <Notice tone="error" message={failure} />}
      {!data ? (
        failure ? null : (
          <Loading />
        )
      ) : total <= 0 ? (
        <Empty>No conversations in this period.</Empty>
      ) : (
        <div className="insights-grid">
          <Card title="Conversation outcomes" className="insights-wide">
            <CardMeta {...scope}>
              Volume, handoffs and how fast a person replied.
            </CardMeta>
            <div className="insights-kpis">
              <StatCard
                label="Conversations"
                icon="messages"
                iconTone="indigo"
                value={formatCount(total)}
                delta={countDelta(total, previous?.total_conversations, {
                  label: compare,
                })}
              />
              <StatCard
                label="Handoffs"
                icon="handoff"
                iconTone="human"
                value={formatCount(data.handoff_count ?? 0)}
                delta={countDelta(
                  data.handoff_count ?? 0,
                  previous?.handoff_count,
                  {
                    upIsGood: false,
                    label: compare,
                  },
                )}
              />
              <StatCard
                label="Handoff rate"
                icon="insights"
                iconTone="sky"
                value={formatPercent(data.handoff_rate)}
                delta={
                  data.handoff_rate == null
                    ? undefined
                    : rateDelta(data.handoff_rate, previous?.handoff_rate, {
                        upIsGood: false,
                        label: compare,
                      })
                }
              />
              <StatCard
                label="First human reply"
                icon="clock"
                iconTone="teal"
                value={formatDuration(data.average_first_human_reply_seconds)}
                delta={
                  data.average_first_human_reply_seconds == null
                    ? undefined
                    : durationDelta(
                        data.average_first_human_reply_seconds,
                        previous?.average_first_human_reply_seconds,
                        { upIsGood: false, label: compare },
                      )
                }
              />
            </div>
          </Card>
          {insights.length > 0 && (
            <Card title="What stands out" className="insights-wide">
              <CardMeta period={`Last ${days} days`}>
                Compares all channels. Worked out from your numbers.
              </CardMeta>
              <InsightList lines={insights} />
            </Card>
          )}
          <ChannelSummaryCards rows={shownBreakdown} total={allChannelsTotal} />
          <div className="insights-row insights-row-3">
            {hasChartData([resolved, open]) && (
              <Card title="Resolution">
                <CardMeta {...scope}>Resolved and still open.</CardMeta>
                <DonutChart
                  label="Resolved and open conversations"
                  slices={[
                    {
                      key: "resolved",
                      label: "Resolved",
                      value: resolved,
                      color: OUTCOME_CHART_COLOR.resolved,
                    },
                    {
                      key: "open",
                      label: "Open",
                      value: open,
                      color: OUTCOME_CHART_COLOR.open,
                    },
                  ]}
                  center={{
                    value: formatCount(total),
                    caption: "Conversations",
                  }}
                />
              </Card>
            )}
            {channels.length > 0 && (
              <Card title="Conversations by channel">
                <CardMeta {...scope}>Where conversations started.</CardMeta>
                <BarList
                  label="Conversations by channel"
                  items={channels}
                  formatValue={formatCount}
                />
              </Card>
            )}
            {sentiment.length > 0 && (
              <Card title="Sentiment">
                <CardMeta {...scope}>How visitors sounded.</CardMeta>
                <StackedBar
                  label="Conversation sentiment"
                  segments={sentiment}
                  formatValue={formatCount}
                />
              </Card>
            )}
          </div>
          {hasMessagingChannels && (
            <Card
              title="Channel performance"
              className="insights-wide"
              data-testid="channel-performance"
            >
              <CardMeta period={`Last ${days} days`}>
                Every channel side by side, whatever the filter says.
              </CardMeta>
              <DataTable
                data-testid="insights-channel-table"
                caption="Channel performance"
                rows={breakdown}
                rowKey={(row) => row.channel}
                columns={[
                  {
                    key: "channel",
                    header: "Channel",
                    cell: (row) => humanLabel(row.channel),
                  },
                  {
                    key: "conversations",
                    header: "Conversations",
                    className: "num",
                    cell: (row) => formatCount(row.conversations),
                  },
                  {
                    key: "handoff",
                    header: "Handoff rate",
                    className: "num",
                    cell: (row) => formatPercent(row.handoff_rate),
                  },
                  {
                    key: "unanswered",
                    header: "Unanswered",
                    className: "num",
                    cell: (row) => formatCount(row.unanswered_questions),
                  },
                  {
                    key: "response",
                    header: "First response",
                    className: "num",
                    cell: (row) =>
                      formatDuration(row.median_first_response_seconds),
                  },
                  {
                    key: "resolved",
                    header: "Resolved",
                    className: "num",
                    cell: (row) => formatPercent(row.resolved_rate),
                  },
                ]}
              />
            </Card>
          )}
          <div className="insights-row">
            {campaigns.length > 0 && (
              <Card
                title="Conversations by campaign"
                data-testid="insights-campaign-list"
              >
                <CardMeta {...scope}>
                  Conversations started by each campaign.
                </CardMeta>
                <BarList
                  label="Conversations by campaign"
                  items={campaigns.map((row) => ({
                    key: row.campaign,
                    label: row.campaign,
                    value: row.conversations,
                    color: OUTCOME_CHART_COLOR.total,
                  }))}
                  formatValue={formatCount}
                />
              </Card>
            )}
            {workload.length > 0 && (
              <Card title="Agent workload">
                <CardMeta {...scope}>
                  Unresolved conversations per team member.
                </CardMeta>
                <BarList
                  label="Open assignments by team member"
                  items={workload.map((item) => ({
                    ...item,
                    color: OUTCOME_CHART_COLOR.total,
                  }))}
                  formatValue={(n) => `${n}`}
                />
              </Card>
            )}
          </div>
        </div>
      )}
      {me?.is_platform_staff && <RagOperatorPanel tenantId={tenantId} />}
    </main>
  );
}
