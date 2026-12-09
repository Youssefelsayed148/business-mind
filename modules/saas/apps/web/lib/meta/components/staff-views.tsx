"use client";

import { useState, type ReactNode } from "react";

import { useSession } from "../../session";
import {
  Button,
  Card,
  DataTable,
  Field,
  LinkButton,
  Notice,
  PageHeader,
  StatCard,
  StatusBadge,
  Toast,
} from "../../ui";
import { metaFailureKind } from "../client";
import { META_COPY } from "../copy";
import { useMetaNative, useMetaResource } from "../hooks";
import {
  getStaffChannelsOverview,
  listStaffLeads,
  listStaffLogs,
  listStaffMessages,
  META_CHANNEL_LABEL,
  META_CHANNELS,
  retryStaffMessage,
  staffLeadsExportUrl,
  type StaffMessage,
} from "../staff";
import { MetaLoading, MetaStateView } from "./states";

import "@/app/staff-many-screen.css";

/**
 * Pick the native staff view while META_NATIVE_ENABLED is on, else keep the Many proxy page
 * (D4b). Waits for the flag answer so the Many page never flashes first.
 */
export function NativeOrMany({
  native,
  many,
}: {
  native: () => ReactNode;
  many: () => ReactNode;
}) {
  const flag = useMetaNative();
  if (flag.loading) return <MetaLoading />;
  return <>{flag.enabled ? native() : many()}</>;
}

function when(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : "Not yet";
}

function OrganizationSelect({
  value,
  onChange,
  label = "Organization",
  allLabel = "All organizations",
  testId,
}: {
  value: string;
  onChange: (value: string) => void;
  label?: string;
  allLabel?: string;
  testId: string;
}) {
  const { staffOrganizations } = useSession();
  return (
    <Field label={label}>
      {(control) => (
        <select
          {...control}
          data-testid={testId}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        >
          <option value="">{allLabel}</option>
          {(staffOrganizations ?? []).map((org) => (
            <option key={org.id} value={org.id}>
              {org.name}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

function ChannelSelect({
  value,
  onChange,
  testId,
}: {
  value: string;
  onChange: (value: string) => void;
  testId: string;
}) {
  return (
    <Field label="Channel">
      {(control) => (
        <select
          {...control}
          data-testid={testId}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        >
          <option value="">All channels</option>
          {META_CHANNELS.map((channel) => (
            <option key={channel} value={channel}>
              {META_CHANNEL_LABEL[channel]}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

/** Channels overview on native data: today's activity across organizations. */
export function NativeChannelsOverview() {
  const { state, reload } = useMetaResource(
    () => getStaffChannelsOverview(1),
    "overview",
  );
  return (
    <>
      <PageHeader
        title="Channels overview"
        purpose="Today's WhatsApp, Messenger and Instagram activity across organizations. Platform staff only."
      />
      <MetaStateView state={state} onRetry={reload} homeHref="/platform">
        {(data) => (
          <>
            <div className="overview-kpis" data-testid="channels-overview">
              <StatCard
                label="Connected accounts"
                icon="check"
                value={data.totals.accounts_connected}
                hint={
                  data.totals.accounts_needs_reauth
                    ? `${data.totals.accounts_needs_reauth} need to reconnect`
                    : undefined
                }
              />
              <StatCard
                label="Messages received today"
                icon="message-dot"
                iconTone="sky"
                value={data.totals.messages_in}
              />
              <StatCard
                label="Messages sent today"
                icon="send"
                iconTone="success"
                value={data.totals.messages_out}
              />
              <StatCard
                label="Failed messages today"
                icon="alert"
                iconTone="warning"
                value={data.totals.failed_sends}
              />
              <StatCard
                label="New leads today"
                icon="user-check"
                iconTone="teal"
                value={data.totals.new_leads}
              />
              <StatCard
                label="Webhook failures today"
                icon="alert"
                iconTone="warning"
                value={data.totals.webhook_failures}
              />
            </div>
            <Card title="Most active organizations">
              <DataTable
                data-testid="channels-overview-orgs"
                caption="Organizations"
                rows={data.organizations}
                rowKey={(row) => row.organization.id}
                empty={<p className="muted">No channel activity today.</p>}
                columns={[
                  {
                    key: "org",
                    header: "Organization",
                    cell: (row) => (
                      <span dir="auto">{row.organization.name}</span>
                    ),
                  },
                  {
                    key: "accounts",
                    header: "Accounts",
                    cell: (row) => row.accounts,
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
                  {
                    key: "leads",
                    header: "New leads",
                    cell: (row) => row.new_leads,
                  },
                ]}
              />
            </Card>
          </>
        )}
      </MetaStateView>
    </>
  );
}

/** Channel leads (contacts with a native identity) across organizations, with a CSV per org. */
export function NativeStaffLeads() {
  const [tenantId, setTenantId] = useState("");
  const [channel, setChannel] = useState("");
  const [search, setSearch] = useState("");
  const [exportTenant, setExportTenant] = useState("");
  const q = search.trim();
  const { state, reload } = useMetaResource(
    () =>
      listStaffLeads({
        tenant_id: tenantId || undefined,
        channel: channel || undefined,
        q: q || undefined,
        limit: 100,
      }),
    `${tenantId}:${channel}:${q}`,
  );
  return (
    <div className="staff-many-page">
      <PageHeader
        title="Leads"
        purpose="People who wrote on a connected WhatsApp, Messenger or Instagram account. Platform staff only."
      />
      <Card title="Filters">
        <div className="staff-many-filter-grid">
          <OrganizationSelect
            value={tenantId}
            onChange={setTenantId}
            testId="native-leads-org"
          />
          <ChannelSelect
            value={channel}
            onChange={setChannel}
            testId="native-leads-channel"
          />
          <Field label="Search name, email, phone or user id">
            {(control) => (
              <input
                {...control}
                type="search"
                dir="auto"
                data-testid="native-leads-search"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            )}
          </Field>
        </div>
      </Card>
      <Card title="Export leads">
        <div className="staff-many-filter-grid">
          <OrganizationSelect
            value={exportTenant}
            onChange={setExportTenant}
            allLabel="Choose an organization"
            testId="leads-export-org"
          />
          {exportTenant ? (
            <LinkButton
              data-testid="leads-export"
              variant="secondary"
              href={staffLeadsExportUrl(exportTenant, channel)}
            >
              Export CSV
            </LinkButton>
          ) : (
            <Button type="button" data-testid="leads-export" disabled>
              Export CSV
            </Button>
          )}
        </div>
      </Card>
      <MetaStateView
        state={state}
        onRetry={reload}
        homeHref="/platform"
        isEmpty={(data) => data.leads.length === 0}
        emptyMessage="No leads yet. Leads appear when someone writes on a connected account."
      >
        {(data) => (
          <Card title={`Lead records (${data.total})`}>
            <DataTable
              data-testid="native-staff-leads"
              caption="Leads"
              rows={data.leads}
              rowKey={(lead) => lead.contact_id}
              columns={[
                {
                  key: "name",
                  header: "Name",
                  cell: (lead) => (
                    <>
                      <strong dir="auto">
                        {lead.display_name || "Unnamed contact"}
                      </strong>
                      <div className="muted" dir="ltr">
                        {lead.phone || lead.email || ""}
                      </div>
                    </>
                  ),
                },
                {
                  key: "org",
                  header: "Organization",
                  cell: (lead) => (
                    <span dir="auto">{lead.organization.name}</span>
                  ),
                },
                {
                  key: "identities",
                  header: "Channels",
                  cell: (lead) => (
                    <>
                      {lead.identities.map((identity) => (
                        <div
                          key={`${identity.channel}:${identity.external_id}`}
                        >
                          <StatusBadge value={identity.channel} tone="info">
                            {META_CHANNEL_LABEL[identity.channel] ??
                              identity.channel}
                          </StatusBadge>{" "}
                          <span className="muted staff-many-id" dir="ltr">
                            {identity.external_id}
                          </span>
                          {identity.account_name && (
                            <span className="muted" dir="auto">
                              {" "}
                              on {identity.account_name}
                            </span>
                          )}
                        </div>
                      ))}
                    </>
                  ),
                },
                {
                  key: "first",
                  header: "First seen",
                  cell: (lead) => when(lead.created_at),
                },
              ]}
            />
          </Card>
        )}
      </MetaStateView>
    </div>
  );
}

const STATUSES = [
  ["", "All statuses"],
  ["failed", "Failed"],
  ["pending", "Pending"],
  ["sent", "Sent"],
  ["delivered", "Delivered"],
  ["read", "Read"],
  ["unconfirmed", "Unconfirmed"],
] as const;

/** Outbound native messages (no text) with retry of a failed send. */
export function NativeStaffMessages({
  initialChannel = "",
}: {
  /** Preselected channel (D5c: the Instagram staff tab opens on Instagram). */
  initialChannel?: string;
} = {}) {
  const [tenantId, setTenantId] = useState("");
  const [channel, setChannel] = useState(initialChannel);
  const [status, setStatus] = useState("failed");
  const [retrying, setRetrying] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const { state, reload } = useMetaResource(
    () =>
      listStaffMessages({
        tenant_id: tenantId || undefined,
        channel: channel || undefined,
        status: status || undefined,
        limit: 100,
      }),
    `${tenantId}:${channel}:${status}`,
  );

  async function retry(message: StaffMessage) {
    setRetrying(message.id);
    setActionError(null);
    try {
      await retryStaffMessage(message);
      setToast("The message was queued to send again.");
      reload();
    } catch (caught) {
      const failure = metaFailureKind(caught);
      setActionError(
        caught instanceof Error && failure === "error"
          ? caught.message
          : META_COPY.failure[failure],
      );
    } finally {
      setRetrying(null);
    }
  }

  return (
    <div className="staff-many-page">
      <PageHeader
        title="Messages"
        purpose="Messages sent on connected channels, and failed sends to retry. Platform staff only."
      />
      <Card title="Filters">
        <div className="staff-many-filter-grid">
          <OrganizationSelect
            value={tenantId}
            onChange={setTenantId}
            testId="native-messages-org"
          />
          <ChannelSelect
            value={channel}
            onChange={setChannel}
            testId="native-messages-channel"
          />
          <Field label="Delivery status">
            {(control) => (
              <select
                {...control}
                data-testid="native-messages-status"
                value={status}
                onChange={(event) => setStatus(event.target.value)}
              >
                {STATUSES.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            )}
          </Field>
        </div>
      </Card>
      {actionError && (
        <Notice tone="error" message={actionError} scope="item" />
      )}
      {toast && <Toast message={toast} onDismiss={() => setToast(null)} />}
      <MetaStateView
        state={state}
        onRetry={reload}
        homeHref="/platform"
        isEmpty={(data) => data.messages.length === 0}
        emptyMessage="No messages match these filters."
      >
        {(data) => (
          <Card title={`Message records (${data.total})`}>
            <DataTable
              data-testid="native-staff-messages"
              caption="Messages"
              rows={data.messages}
              rowKey={(message) => message.id}
              columns={[
                {
                  key: "org",
                  header: "Organization",
                  cell: (message) => (
                    <span dir="auto">{message.organization.name}</span>
                  ),
                },
                {
                  key: "channel",
                  header: "Channel",
                  cell: (message) => (
                    <>
                      {META_CHANNEL_LABEL[message.channel] ?? message.channel}
                      {message.account_name && (
                        <div className="muted" dir="auto">
                          {message.account_name}
                        </div>
                      )}
                    </>
                  ),
                },
                {
                  key: "status",
                  header: "Status",
                  cell: (message) => (
                    <>
                      <StatusBadge
                        value={message.delivery_status ?? "unknown"}
                        tone={
                          message.delivery_status === "failed"
                            ? "danger"
                            : "neutral"
                        }
                      />
                      {message.error_code && (
                        <div className="muted" dir="ltr">
                          {message.error_code}
                        </div>
                      )}
                    </>
                  ),
                },
                {
                  key: "sent",
                  header: "Created",
                  cell: (message) => when(message.created_at),
                },
                {
                  key: "action",
                  header: "Action",
                  cell: (message) =>
                    message.retryable ? (
                      <Button
                        type="button"
                        variant="quiet"
                        data-testid={`native-retry-${message.id}`}
                        disabled={retrying !== null}
                        onClick={() => void retry(message)}
                      >
                        {retrying === message.id ? "Retrying" : "Retry"}
                      </Button>
                    ) : message.delivery_status === "failed" ? (
                      <span className="muted">Connection paused</span>
                    ) : null,
                },
              ]}
            />
          </Card>
        )}
      </MetaStateView>
    </div>
  );
}

const LEVEL_TONE = {
  info: "neutral",
  warning: "warning",
  error: "danger",
} as const;

/** Meta audit events and failed webhook deliveries (never payloads). */
export function NativeStaffLogs() {
  const [tenantId, setTenantId] = useState("");
  const [level, setLevel] = useState("");
  const [source, setSource] = useState("");
  const { state, reload } = useMetaResource(
    () =>
      listStaffLogs({
        tenant_id: tenantId || undefined,
        level: level || undefined,
        source: source || undefined,
        limit: 200,
      }),
    `${tenantId}:${level}:${source}`,
  );
  return (
    <div className="staff-many-page">
      <PageHeader
        title="Logs"
        purpose="Channel actions and failed webhook deliveries. Platform staff only."
      />
      <Card title="Filters">
        <div className="staff-many-filter-grid">
          <OrganizationSelect
            value={tenantId}
            onChange={setTenantId}
            testId="native-logs-org"
          />
          <Field label="Level">
            {(control) => (
              <select
                {...control}
                data-testid="native-logs-level"
                value={level}
                onChange={(event) => setLevel(event.target.value)}
              >
                <option value="">All levels</option>
                <option value="info">Info</option>
                <option value="warning">Warning</option>
                <option value="error">Error</option>
              </select>
            )}
          </Field>
          <Field label="Source">
            {(control) => (
              <select
                {...control}
                data-testid="native-logs-source"
                value={source}
                onChange={(event) => setSource(event.target.value)}
              >
                <option value="">All sources</option>
                <option value="audit">Actions</option>
                <option value="webhook">Webhook deliveries</option>
              </select>
            )}
          </Field>
        </div>
      </Card>
      <MetaStateView
        state={state}
        onRetry={reload}
        homeHref="/platform"
        isEmpty={(data) => data.logs.length === 0}
        emptyMessage="No log entries match these filters."
      >
        {(data) => (
          <Card title="Log entries">
            <DataTable
              data-testid="native-staff-logs"
              caption="Logs"
              rows={data.logs}
              rowKey={(log) => `${log.source}:${log.id}`}
              columns={[
                {
                  key: "when",
                  header: "When",
                  cell: (log) => when(log.created_at),
                },
                {
                  key: "level",
                  header: "Level",
                  cell: (log) => (
                    <StatusBadge
                      value={log.level}
                      tone={LEVEL_TONE[log.level]}
                    />
                  ),
                },
                {
                  key: "event",
                  header: "Event",
                  cell: (log) => (
                    <>
                      <strong>{log.message}</strong>
                      <div className="muted" dir="ltr">
                        {log.event_type}
                      </div>
                    </>
                  ),
                },
                {
                  key: "org",
                  header: "Organization",
                  cell: (log) =>
                    log.organization ? (
                      <span dir="auto">{log.organization.name}</span>
                    ) : (
                      <span className="muted">Not linked</span>
                    ),
                },
                {
                  key: "actor",
                  header: "By",
                  cell: (log) =>
                    log.actor_email ?? <span className="muted">System</span>,
                },
              ]}
            />
          </Card>
        )}
      </MetaStateView>
    </div>
  );
}
