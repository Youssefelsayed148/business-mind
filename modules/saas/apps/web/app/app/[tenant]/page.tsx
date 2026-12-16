"use client";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { CardMeta } from "@/components/app/card-meta";
import { ConversationTrendCard } from "@/components/app/conversation-trend-card";
import { InsightList } from "@/components/app/insight-list";
import { channelInsights } from "@/lib/insights";
import "@/app/overview-screen.css";
import {
  OUTCOME_CHART_COLOR,
  StackedBar,
  countDelta,
  formatCount,
  formatDuration,
  formatPercent,
  formatRelativeTime,
  hasChartData,
  lastDaysRange,
  rateDelta,
} from "@/lib/charts";
import { ConnectedChannelsCard } from "@/lib/channel-card";
import { MetaActivityCard } from "@/lib/meta/components";
import { ChannelIcon } from "@/lib/channel-icon";
import { QuickConversationDialog } from "@/lib/quick-conversation-dialog";
import { humanLabel } from "@/lib/labels";
import * as api from "@/lib/api";
import { useCapabilities } from "@/lib/capabilities";
import { useSession } from "@/lib/session";
import {
  Card,
  Empty,
  LinkButton,
  Loading,
  Meter,
  Notice,
  PageHeader,
  StatCard,
  StatusBadge,
} from "@/lib/ui";
import { Icon } from "@/lib/icons";
import { SetupCard } from "@/lib/setup-guide";
import { useSetup } from "@/lib/use-setup";

type Extras = {
  days: api.ConversationTimeseriesDay[];
  analytics: api.HandoffAnalytics | null;
  modelAlert: string | null;
  channels: api.TenantChannel[];
};

const EMPTY_EXTRAS: Extras = {
  days: [],
  analytics: null,
  modelAlert: null,
  channels: [],
};
const PREVIOUS_LABEL = "vs previous 30 days";

export default function TenantOverview() {
  const { tenant } = useParams<{ tenant: string }>();
  const setup = useSetup(tenant);
  const { me, loading } = useSession();
  const { caps: bellCaps } = useCapabilities(tenant);
  const canReadKnowledge = !!me?.is_platform_staff || bellCaps.client_owned;
  const router = useRouter();
  const [data, setData] = useState<{
    counts: api.InboxCounts;
    bots: api.Bot[];
    quota: api.TenantQuotaStatus;
    recent: api.InboxResponse;
    published: boolean | null;
  } | null>(null);
  const [extras, setExtras] = useState<Extras>(EMPTY_EXTRAS);
  const [error, setError] = useState<string | null>(null);
  const [quickConvo, setQuickConvo] = useState<api.InboxConversation | null>(
    null,
  );
  const [busyConvoId, setBusyConvoId] = useState<string | null>(null);

  const handleDirectTakeover = useCallback(
    async (row: api.InboxConversation) => {
      setBusyConvoId(row.id);
      try {
        await api.inboxAction(tenant, row.id, "takeover");
        const updated: Partial<api.InboxConversation> = {
          mode: "human",
          status: row.status === "waiting_human" ? "open" : row.status,
        };
        setData((prev) => {
          if (!prev) return prev;
          return {
            ...prev,
            recent: {
              ...prev.recent,
              conversations: prev.recent.conversations.map((c) =>
                c.id === row.id ? { ...c, ...updated } : c,
              ),
            },
          };
        });
        setQuickConvo({ ...row, ...updated });
      } catch {
        /* Keep as is */
      } finally {
        setBusyConvoId(null);
      }
    },
    [tenant],
  );

  const handleConversationUpdated = useCallback(
    (id: string, updated: Partial<api.InboxConversation>) => {
      setData((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          recent: {
            ...prev.recent,
            conversations: prev.recent.conversations.map((c) =>
              c.id === id ? { ...c, ...updated } : c,
            ),
          },
        };
      });
      setQuickConvo((prev) =>
        prev && prev.id === id ? { ...prev, ...updated } : prev,
      );
    },
    [],
  );
  const load = useCallback(async () => {
    try {
      const [counts, bots, quota, recent] = await Promise.all([
        api.inboxCounts(tenant),
        api.listBots(tenant, false),
        api.tenantQuota(tenant),
        api.listInbox(tenant, { limit: "5" }),
      ]);
      // The checklist refers to the first current bot only; no per-bot request fan-out.
      const revisions =
        bots[0] && canReadKnowledge
          ? await api.listRevisions(tenant, bots[0].id)
          : null;
      setData({
        counts,
        bots,
        quota,
        recent,
        published: revisions ? Boolean(revisions.published_revision_id) : null,
      });
      setError(null);
      // Charts and the health alert are optional: a failure leaves them out.
      const { from, to } = lastDaysRange(30);
      const firstBot = bots[0];
      const [series, analytics, readiness, channels] = await Promise.allSettled(
        [
          api.conversationTimeseries(tenant, from, to),
          api.handoffAnalytics(tenant, from, to),
          canReadKnowledge && firstBot
            ? api.getBotReadiness(tenant, firstBot.id)
            : Promise.resolve(null),
          api.listTenantChannels(tenant),
        ],
      );
      const days =
        series.status === "fulfilled" && Array.isArray(series.value?.days)
          ? series.value.days
          : [];
      const stats =
        analytics.status === "fulfilled" &&
        analytics.value &&
        typeof analytics.value.total_conversations === "number"
          ? analytics.value
          : null;
      const model =
        readiness.status === "fulfilled" &&
        Array.isArray(readiness.value?.items)
          ? readiness.value.items.find((item) => item.id === "model_reachable")
          : undefined;
      setExtras({
        days,
        analytics: stats,
        modelAlert: model && model.status !== "ok" ? model.detail : null,
        channels:
          channels.status === "fulfilled" &&
          Array.isArray(channels.value?.items)
            ? channels.value.items
            : [],
      });
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : "Could not load overview.",
      );
    }
  }, [tenant, canReadKnowledge]);
  useEffect(() => {
    if (!loading && !me) router.replace("/login");
    if (!me) return;
    const timer = setTimeout(() => void load(), 0);
    return () => clearTimeout(timer);
  }, [me, loading, router, load]);
  // The older two-step panel only where the setup guide is not available.
  const legacySetup = setup.hidden || (!!setup.state && !setup.state.steps);
  const base = `/app/${tenant}`;
  const firstBot = data?.bots[0];
  const { days, analytics, modelAlert, channels } = extras;
  const resolved = analytics?.resolved_vs_open?.resolved ?? 0;
  const open = analytics?.resolved_vs_open?.open ?? 0;
  const showTrend = hasChartData(days.map((day) => day.conversations));
  const showOutcomes = hasChartData([resolved, open]);
  const totalOutcomes = resolved + open;
  const insights = channelInsights(
    analytics?.channel_breakdown ?? [],
    formatDuration,
  );
  const resolutionRate = totalOutcomes > 0 ? resolved / totalOutcomes : 0;
  const visibleKeys = (keys: string[] | undefined) =>
    (Array.isArray(keys) ? keys : []).filter(
      (key) => canReadKnowledge || key !== "bots",
    );
  const atLimit = visibleKeys(data?.quota.at_limit);
  const approaching = visibleKeys(data?.quota.warnings).filter(
    (key) => !atLimit.includes(key),
  );
  const setupDone = !!data && data.bots.length > 0 && !!data.published;
  return (
    <main className="overview-screen">
      <PageHeader
        title="Overview"
        purpose="See what needs attention and keep your assistant ready to help."
        actions={
          <LinkButton
            variant="primary"
            iconEnd="external"
            href={`${base}/inbox`}
          >
            Open inbox
          </LinkButton>
        }
      />
      <SetupCard tenant={tenant} setup={setup} />
      {error && (
        <Notice message={error} tone="error" onRetry={() => void load()} />
      )}
      {!data && !error && <Loading label="Loading workspace overview..." />}
      {data && (
        <>
          {canReadKnowledge && modelAlert && firstBot && (
            <div className="overview-alert" role="alert">
              <Icon name="alert" size={18} />
              <p dir="auto">{modelAlert}</p>
              <LinkButton
                variant="secondary"
                size="sm"
                href={`${base}/bots/${firstBot.id}/settings`}
              >
                Open settings
              </LinkButton>
            </div>
          )}
          <div className="overview-kpis" aria-label="Inbox counts">
            <StatCard
              label="Waiting for a reply"
              hint="Asked for a person. All channels, now."
              icon="clock"
              iconTone={data.counts.waiting_human ? "warning" : "accent"}
              value={formatCount(data.counts.waiting_human)}
            />
            <StatCard
              label="Assigned to me"
              hint="Yours to answer. All channels, now."
              icon="user-check"
              value={formatCount(data.counts.assigned_to_me)}
            />
            <StatCard
              label="Unread conversations"
              hint="Threads with new messages. All channels, now."
              icon="message-dot"
              iconTone="sky"
              value={formatCount(data.counts.unread_conversations)}
            />
            <StatCard
              label="Unread messages"
              hint="Not read yet. All channels, now."
              icon="mail"
              iconTone="teal"
              value={formatCount(data.counts.unread_messages)}
            />
            {analytics && (
              <>
                <StatCard
                  label="Conversations (30 days)"
                  hint="Newly started. All channels incl. website."
                  icon="messages"
                  iconTone="indigo"
                  value={formatCount(analytics.total_conversations)}
                  delta={countDelta(
                    analytics.total_conversations,
                    analytics.previous?.total_conversations,
                    { label: PREVIOUS_LABEL },
                  )}
                />
                <StatCard
                  label="Handoff rate"
                  hint="Share passed to a person. All channels, 30 days."
                  icon="handoff"
                  iconTone="human"
                  value={formatPercent(analytics.handoff_rate)}
                  delta={rateDelta(
                    analytics.handoff_rate,
                    analytics.previous?.handoff_rate,
                    { upIsGood: false, label: PREVIOUS_LABEL },
                  )}
                />
              </>
            )}
          </div>
          <MetaActivityCard tenantId={tenant} />
          {canReadKnowledge && !setupDone && legacySetup && (
            <section
              className="overview-setup"
              aria-labelledby="overview-setup-title"
            >
              <div className="setup-intro">
                <h2 id="overview-setup-title">Your first assistant</h2>
                <p>
                  {(data.bots.length ? 1 : 0) + (data.published ? 1 : 0)} of 2
                  steps done. Finish setup so visitors get answers.
                </p>
                <span className="setup-progress" aria-hidden="true">
                  <i
                    style={{
                      inlineSize: `${((data.bots.length ? 1 : 0) + (data.published ? 1 : 0)) * 50}%`,
                    }}
                  />
                </span>
              </div>
              <ol className="overview-setup-steps">
                <li data-done={data.bots.length > 0}>
                  <Link href={`${base}/bots`}>
                    <span className="setup-mark" aria-hidden="true">
                      <Icon
                        name={data.bots.length ? "check" : "bot"}
                        size={14}
                      />
                    </span>
                    <span>
                      {data.bots.length
                        ? "First bot created"
                        : "Create your first bot"}
                    </span>
                  </Link>
                </li>
                {data.bots[0] && (
                  <li data-done={!!data.published}>
                    <Link href={`${base}/bots/${data.bots[0].id}/knowledge`}>
                      <span className="setup-mark" aria-hidden="true">
                        <Icon
                          name={data.published ? "check" : "data"}
                          size={14}
                        />
                      </span>
                      <span className="setup-text">
                        <span>
                          {data.published
                            ? "Knowledge published"
                            : "Publish knowledge"}
                        </span>
                        <small dir="auto">{data.bots[0].name}</small>
                      </span>
                      <Icon name="arrow-right" size={14} className="setup-go" />
                    </Link>
                  </li>
                )}
              </ol>
            </section>
          )}
          {(showTrend || showOutcomes) && (
            <div className="overview-row overview-charts">
              {showTrend && <ConversationTrendCard days={days} />}
              {showOutcomes && (
                <Card title="Outcomes">
                  <CardMeta period="Last 30 days">
                    Resolved and still open.
                  </CardMeta>
                  <div className="outcomes-summary-card">
                    <div className="outcomes-metric-header">
                      <div className="outcomes-rate">
                        <span className="outcomes-rate-val">
                          {formatPercent(resolutionRate)}
                        </span>
                        <span className="outcomes-rate-label">
                          Resolution rate
                        </span>
                      </div>
                      <div className="outcomes-total">
                        <span className="outcomes-total-val">
                          {formatCount(totalOutcomes)}
                        </span>
                        <span className="outcomes-total-label">
                          Conversations
                        </span>
                      </div>
                    </div>
                    <div className="outcomes-bar-wrap">
                      <StackedBar
                        label="Resolved and open conversations"
                        segments={[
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
                      />
                    </div>
                  </div>
                </Card>
              )}
            </div>
          )}
          {insights.length > 0 && (
            <Card title="What stands out">
              <CardMeta period="Last 30 days">
                Worked out from your numbers, by channel.
              </CardMeta>
              <InsightList lines={insights} />
            </Card>
          )}
          <Card
            title="Recent conversations"
            actions={
              <LinkButton
                variant="ghost"
                size="sm"
                iconEnd="arrow-right"
                href={`${base}/inbox`}
              >
                View inbox
              </LinkButton>
            }
          >
            <CardMeta>The five latest, newest first.</CardMeta>
            {!data.recent.conversations.length ? (
              <Empty>
                No conversations yet. New visitor conversations will appear
                here.
              </Empty>
            ) : (
              <ul className="recent-list">
                {data.recent.conversations.slice(0, 5).map((row) => (
                  <li key={row.id} className="recent-item">
                    <div className="recent-main-row">
                      <div className="recent-avatar-wrap">
                        <span className="recent-avatar" aria-hidden="true">
                          {(row.contact_name || "Visitor")
                            .trim()
                            .charAt(0)
                            .toUpperCase()}
                        </span>
                        <span
                          className="recent-channel-subbadge"
                          data-channel={row.channel}
                          title={humanLabel(row.channel)}
                        >
                          <ChannelIcon channel={row.channel} size={11} />
                        </span>
                      </div>
                      <div className="recent-main">
                        <div className="recent-header-line">
                          <strong dir="auto">
                            {row.contact_name || "Visitor"}
                          </strong>
                          <StatusBadge value={row.status} />
                          <small className="recent-time">
                            {formatRelativeTime(row.last_message_at)}
                          </small>
                        </div>
                        <span className="recent-preview" dir="auto">
                          {row.last_message || "New conversation"}
                        </span>
                      </div>
                      <div className="recent-actions">
                        {row.status !== "resolved" && row.mode !== "human" && (
                          <button
                            type="button"
                            className="recent-btn-takeover"
                            title="Quick takeover without leaving page"
                            disabled={busyConvoId === row.id}
                            onClick={() => void handleDirectTakeover(row)}
                          >
                            <Icon name="user-check" size={13} />
                            <span>Take over</span>
                          </button>
                        )}
                        <button
                          type="button"
                          className="recent-btn-reply"
                          title="Quick reply without leaving page"
                          onClick={() => setQuickConvo(row)}
                        >
                          <Icon name="messages" size={13} />
                          <span>Quick reply</span>
                        </button>
                        <Link
                          href={`${base}/inbox/${row.id}`}
                          className="recent-btn-open"
                          title="Open full thread in inbox"
                        >
                          <Icon name="external" size={13} />
                        </Link>
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <div className="overview-row overview-bottom">
            <section className="overview-usage" aria-label="Plan usage">
              <div className="section-heading">
                <h2>Plan usage</h2>
                <span className="badge">{data.quota.plan}</span>
              </div>
              <div className="usage-meters">
                {Object.entries(data.quota.usage)
                  .filter(
                    ([key]) =>
                      Number.isFinite(data.quota.limits[key]) &&
                      (canReadKnowledge || key !== "bots"),
                  )
                  .map(([key, value]) => (
                    <div key={key} className="usage-item">
                      <span className="usage-label">{humanLabel(key)}</span>
                      <Meter
                        label={humanLabel(key)}
                        used={value}
                        limit={data.quota.limits[key]}
                      />
                    </div>
                  ))}
              </div>
              {atLimit.length > 0 && (
                <p role="status" className="usage-warning" data-tone="danger">
                  Plan limit reached for {atLimit.map(humanLabel).join(", ")}.
                </p>
              )}
              {approaching.length > 0 && (
                <p role="status" className="usage-warning" data-tone="warning">
                  Approaching the plan limit for{" "}
                  {approaching.map(humanLabel).join(", ")}.
                </p>
              )}
              {canReadKnowledge && (
                <p className="usage-footnote">
                  Plan limits are provisional. Chat tokens reported by the
                  provider this month (all bots):{" "}
                  {data.quota.measured_tokens_this_month}
                </p>
              )}
            </section>
            <ConnectedChannelsCard items={channels} />
          </div>
          {quickConvo && (
            <QuickConversationDialog
              key={quickConvo.id}
              tenantId={tenant}
              conversation={quickConvo}
              isOpen={!!quickConvo}
              onClose={() => setQuickConvo(null)}
              onUpdateConversation={handleConversationUpdated}
            />
          )}
        </>
      )}
    </main>
  );
}
