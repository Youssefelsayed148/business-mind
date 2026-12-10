"use client";

import { Card, DataTable, StatCard } from "../../ui";
import { useMetaNative, useMetaResource } from "../hooks";
import {
  getMetaOverview,
  META_CHANNEL_LABEL,
  type MetaOverview,
} from "../staff";
import { MetaStateView } from "./states";

const NEVER = new Promise<MetaOverview>(() => undefined);

/**
 * Client activity card on the Overview (D4b): messages in and out per channel, active
 * conversations, new channel leads, connected Meta accounts and failed sends, from native
 * data in the caller's locations. Renders nothing while native Meta is off, and nothing
 * when the route is not available to the caller.
 */
export function MetaActivityCard({
  tenantId,
  days = 7,
}: {
  tenantId: string;
  days?: number;
}) {
  const native = useMetaNative();
  const { state, reload } = useMetaResource(
    () => (native.enabled ? getMetaOverview(tenantId, days) : NEVER),
    `${tenantId}:${days}:${native.enabled ? "on" : "off"}`,
  );
  if (!native.enabled) return null;
  if (
    state.kind === "failed" &&
    (state.failure === "not_available" || state.failure === "forbidden")
  )
    return null;
  return (
    <Card title={`Channel activity (${days} days)`}>
      <div data-testid="meta-activity-card">
        <MetaStateView state={state} onRetry={reload}>
          {(data) => (
            <>
              <div className="overview-kpis" aria-label="Channel activity">
                <StatCard
                  label="Messages received"
                  icon="message-dot"
                  iconTone="sky"
                  value={data.totals.messages_in}
                />
                <StatCard
                  label="Messages sent"
                  icon="send"
                  iconTone="success"
                  value={data.totals.messages_out}
                />
                <StatCard
                  label="Active conversations"
                  icon="messages"
                  iconTone="indigo"
                  value={data.totals.active_conversations}
                />
                <StatCard
                  label="New channel leads"
                  icon="user-check"
                  iconTone="teal"
                  value={data.totals.new_leads}
                />
                <StatCard
                  label="Connected accounts"
                  icon="check"
                  value={data.accounts.connected}
                  hint={
                    data.accounts.needs_reauth
                      ? `${data.accounts.needs_reauth} need to reconnect`
                      : undefined
                  }
                />
                <StatCard
                  label="Failed sends"
                  icon="alert"
                  iconTone={data.totals.failed_sends ? "warning" : "accent"}
                  value={data.totals.failed_sends}
                />
              </div>
              <DataTable
                data-testid="meta-activity-channels"
                caption="Messages per channel"
                rows={data.channels}
                rowKey={(row) => row.channel}
                columns={[
                  {
                    key: "channel",
                    header: "Channel",
                    cell: (row) => META_CHANNEL_LABEL[row.channel],
                  },
                  {
                    key: "in",
                    header: "Received",
                    cell: (row) => row.messages_in,
                  },
                  {
                    key: "out",
                    header: "Sent",
                    cell: (row) => row.messages_out,
                  },
                  {
                    key: "failed",
                    header: "Failed",
                    cell: (row) => row.failed_sends,
                  },
                ]}
              />
            </>
          )}
        </MetaStateView>
      </div>
    </Card>
  );
}
