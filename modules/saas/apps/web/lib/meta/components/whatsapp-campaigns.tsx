"use client";

/**
 * Native WhatsApp campaigns (Phase D, D2c): list, create, detail with dry run, start,
 * pause, resume (audited note), cancel and live stats. Data from
 * `lib/meta/whatsapp-campaigns.ts`; copy from META_COPY.whatsappCampaigns.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type ReactNode } from "react";

import {
  RECORD_TITLE,
  RecordCount,
  RecordName,
  RecordTable,
} from "@/components/app/record-table";

import {
  Button,
  Card,
  ConfirmAction,
  Field,
  LinkButton,
  Notice,
  PageHeader,
  StatCard,
  StatusBadge,
  Toast,
  type StatusTone,
} from "../../ui";
import { MetaError } from "../client";
import { META_COPY } from "../copy";
import { useMetaResource } from "../hooks";
import {
  changeWaCampaign,
  createWaCampaign,
  dryRunWaCampaign,
  getWaCampaignStats,
  listWaCampaigns,
  listWaHealth,
  waCampaignIsFinal,
  type WaCampaignAction,
  type WaCampaignStats,
  type WaDryRun,
  type WaHealth,
  type WaVariableSpec,
} from "../whatsapp-campaigns";
import { MetaEmpty, MetaStateView } from "./states";

import "@/app/whatsapp-screen.css";

const COPY = META_COPY.whatsappCampaigns;
const REFRESH_MS = 5000;

const STATUS_TONE: Record<string, StatusTone> = {
  draft: "draft",
  scheduled: "info",
  running: "info",
  paused: "warning",
  completed: "success",
  cancelled: "neutral",
  failed: "danger",
};

const TEMPLATE_TONE: Record<string, StatusTone> = {
  approved: "success",
  pending: "info",
  unknown: "neutral",
  rejected: "danger",
  paused: "warning",
  disabled: "danger",
  missing: "danger",
};

/** A reason or status code in plain words. */
export function waReasonText(code: string): string {
  return COPY.reason[code] ?? code.replaceAll("_", " ");
}

function formatWhen(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : "";
}

/** The server's own words for a refused action (409/422), otherwise a fallback. */
function actionError(caught: unknown, fallback: string): string {
  if (
    caught instanceof MetaError &&
    (caught.status === 409 || caught.status === 422 || caught.status === 429) &&
    caught.message
  )
    return caught.message;
  return fallback;
}

export function WaCampaignStatusBadge({ status }: { status: string }) {
  return (
    <StatusBadge
      value={status}
      tone={STATUS_TONE[status] ?? "neutral"}
      data-testid="wa-native-campaign-status"
    >
      {COPY.status[status] ?? status}
    </StatusBadge>
  );
}

function numberName(health: WaHealth[], accountId: string): string {
  const row = health.find((item) => item.account_id === accountId);
  return row ? row.display_name || row.phone_number_id : "";
}

/* ---- list ------------------------------------------------------------------------------ */

export function WhatsappCampaignsPanel({ tenantId }: { tenantId: string }) {
  const base = `/app/${tenantId}/whatsapp/campaigns`;
  const { state, reload } = useMetaResource(
    () =>
      Promise.all([listWaCampaigns(tenantId), listWaHealth(tenantId)]).then(
        ([campaigns, health]) => ({ campaigns, health }),
      ),
    tenantId,
  );
  const newButton = (
    <LinkButton
      href={`${base}/new`}
      variant="primary"
      icon="plus"
      data-testid="wa-native-campaign-new"
    >
      {COPY.newCampaign}
    </LinkButton>
  );
  return (
    <div className="wa-stack" data-testid="wa-native-campaigns">
      <PageHeader
        title={COPY.title}
        purpose={COPY.purpose}
        actions={
          state.kind === "ready" && state.data.health.length > 0
            ? newButton
            : undefined
        }
      />
      <MetaStateView
        state={state}
        onRetry={reload}
        homeHref={`/app/${tenantId}`}
        loadingLabel={COPY.loading}
      >
        {({ campaigns, health }) =>
          health.length === 0 ? (
            <MetaEmpty
              message={COPY.noNumber}
              action={
                <LinkButton href={`/app/${tenantId}/channels#whatsapp`}>
                  {COPY.openChannels}
                </LinkButton>
              }
            />
          ) : campaigns.length === 0 ? (
            <MetaEmpty message={COPY.empty} action={newButton} />
          ) : (
            <Card
              title="All campaigns"
              actions={<RecordCount count={campaigns.length} noun="campaign" />}
            >
              <div data-testid="wa-native-campaigns-table">
                <RecordTable
                  caption={COPY.title}
                  rows={campaigns}
                  rowKey={(row) => row.id}
                  rowHref={(row) => `${base}/${row.id}`}
                  columns={[
                    {
                      key: "name",
                      header: COPY.columns.name,
                      cell: (row) => (
                        <RecordName
                          name={row.name}
                          title={
                            <Link
                              href={`${base}/${row.id}`}
                              dir="auto"
                              data-testid={`wa-native-campaign-${row.id}`}
                              data-slot="record-link"
                              className={RECORD_TITLE}
                            >
                              {row.name}
                            </Link>
                          }
                          details={
                            <span className="text-xs text-muted-foreground md:hidden">
                              {row.sent_count} of {row.total_recipients} sent
                            </span>
                          }
                        />
                      ),
                    },
                    {
                      key: "number",
                      header: COPY.columns.number,
                      className: "hidden xl:table-cell",
                      cell: (row) => (
                        <span dir="auto">
                          {numberName(health, row.account_id)}
                        </span>
                      ),
                    },
                    {
                      key: "template",
                      header: COPY.columns.template,
                      className: "hidden lg:table-cell",
                      cell: (row) => (
                        <span dir="ltr">
                          {COPY.templateLine(
                            row.template_name,
                            row.template_language,
                          )}
                        </span>
                      ),
                    },
                    {
                      key: "status",
                      header: COPY.columns.status,
                      cell: (row) => (
                        <WaCampaignStatusBadge status={row.status} />
                      ),
                    },
                    {
                      key: "progress",
                      header: COPY.columns.progress,
                      className: "hidden whitespace-normal md:table-cell",
                      cell: (row) =>
                        COPY.progress(
                          row.sent_count,
                          row.total_recipients,
                          row.failed_count,
                          row.skipped_count,
                        ),
                    },
                    {
                      key: "created",
                      header: COPY.columns.created,
                      className: "hidden text-muted-foreground xl:table-cell",
                      cell: (row) =>
                        row.created_at
                          ? new Date(row.created_at).toLocaleDateString()
                          : "",
                    },
                  ]}
                />
              </div>
            </Card>
          )
        }
      </MetaStateView>
    </div>
  );
}

/* ---- detail ---------------------------------------------------------------------------- */

export function WhatsappCampaignDetail({
  tenantId,
  campaignId,
}: {
  tenantId: string;
  campaignId: string;
}) {
  const listHref = `/app/${tenantId}/whatsapp/campaigns`;
  const { state, reload } = useMetaResource(
    () => getWaCampaignStats(tenantId, campaignId),
    `${tenantId}:${campaignId}`,
  );
  // Fresh numbers replace the loaded ones without going back to the loading state.
  const [live, setLive] = useState<WaCampaignStats | null>(null);
  const stats = live ?? (state.kind === "ready" ? state.data : null);
  const final = stats ? waCampaignIsFinal(stats.campaign.status) : true;
  const refresh = useCallback(() => {
    getWaCampaignStats(tenantId, campaignId).then(setLive, () => undefined);
  }, [tenantId, campaignId]);

  useEffect(() => {
    if (final) return;
    const timer = window.setInterval(refresh, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [final, refresh]);

  const back = (
    <LinkButton href={listHref} variant="ghost" icon="arrow-left">
      {COPY.back}
    </LinkButton>
  );
  if (!stats)
    return (
      <div className="wa-stack">
        <PageHeader eyebrow={back} title={COPY.title} />
        <MetaStateView state={state} onRetry={reload} homeHref={listHref}>
          {() => null}
        </MetaStateView>
      </div>
    );
  return (
    <CampaignBody
      tenantId={tenantId}
      stats={stats}
      back={back}
      onChanged={refresh}
    />
  );
}

function CampaignBody({
  tenantId,
  stats,
  back,
  onChanged,
}: {
  tenantId: string;
  stats: WaCampaignStats;
  back: ReactNode;
  onChanged: () => void;
}) {
  const campaign = stats.campaign;
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [dryRun, setDryRun] = useState<WaDryRun | null>(null);
  const editable = ["draft", "scheduled"].includes(campaign.status);
  const live = ["draft", "scheduled", "running", "paused"].includes(
    campaign.status,
  );

  async function act(action: WaCampaignAction) {
    setBusy(action);
    setError(null);
    try {
      await changeWaCampaign(tenantId, campaign.id, action, note.trim());
      setToast(
        {
          start: COPY.startQueued,
          pause: COPY.pausedDone,
          resume: COPY.resumedDone,
          cancel: COPY.cancelledDone,
        }[action],
      );
      if (action === "resume") setNote("");
      onChanged();
    } catch (caught) {
      setError(actionError(caught, COPY.actionFailed));
    } finally {
      setBusy(null);
    }
  }

  async function runDry() {
    setBusy("dry-run");
    setError(null);
    try {
      setDryRun(await dryRunWaCampaign(tenantId, campaign.id));
    } catch (caught) {
      setError(actionError(caught, COPY.actionFailed));
    } finally {
      setBusy(null);
    }
  }

  const metrics = [
    ["recipients", campaign.total_recipients, "contacts", "accent"],
    ["sent", campaign.sent_count, "send", "sky"],
    ["delivered", campaign.delivered_count, "check", "teal"],
    ["read", campaign.read_count, "eye", "success"],
    ["failed", campaign.failed_count, "alert", "warning"],
    ["skipped", campaign.skipped_count, "minus", "human"],
  ] as const;
  const statuses = Object.entries(stats.recipient_statuses);
  const reasons = Object.entries(stats.reasons);
  const pausedText =
    campaign.status === "paused" && campaign.paused_reason
      ? (COPY.paused[campaign.paused_reason] ??
        COPY.pausedOther(waReasonText(campaign.paused_reason)))
      : null;

  return (
    <div className="wa-stack" data-testid="wa-native-campaign-detail">
      <PageHeader
        eyebrow={back}
        title={<span dir="auto">{campaign.name}</span>}
        purpose={
          <>
            {COPY.created(formatWhen(campaign.created_at))}
            {!waCampaignIsFinal(campaign.status) && <> · {COPY.liveRefresh}</>}
          </>
        }
        actions={<WaCampaignStatusBadge status={campaign.status} />}
      />
      {error && <Notice message={error} tone="error" scope="item" />}
      {pausedText && (
        <div
          className="wa-banner"
          data-tone="warning"
          data-testid="wa-native-paused"
        >
          <p dir="auto">{pausedText}</p>
        </div>
      )}
      <dl className="wa-facts">
        <div>
          <dt>{COPY.templateStatus}</dt>
          <dd>
            <span dir="ltr">
              {COPY.templateLine(
                campaign.template_name,
                campaign.template_language,
              )}
            </span>{" "}
            <StatusBadge
              value={campaign.template_status}
              tone={TEMPLATE_TONE[campaign.template_status] ?? "neutral"}
              data-testid="wa-native-template-status"
            >
              {COPY.templateStatusLabel[campaign.template_status] ??
                campaign.template_status}
            </StatusBadge>
          </dd>
        </div>
      </dl>
      {editable && campaign.template_status !== "approved" && (
        <Notice message={COPY.templateNotApproved} scope="item" />
      )}
      <div className="wa-metrics" data-testid="wa-native-metrics">
        {metrics.map(([key, value, icon, tone]) => (
          <StatCard
            key={key}
            label={COPY.metrics[key]}
            value={value}
            icon={icon}
            iconTone={tone}
            data-testid={`wa-native-metric-${key}`}
          />
        ))}
      </div>
      <Card title={COPY.statusDetail}>
        {statuses.length === 0 ? (
          <p className="muted">{COPY.statusDetailEmpty}</p>
        ) : (
          <ul className="wa-counts" data-testid="wa-native-statuses">
            {statuses.map(([key, count]) => (
              <li key={key} data-status={key}>
                <span>{waReasonText(key)}</span>
                <strong>{count}</strong>
              </li>
            ))}
          </ul>
        )}
      </Card>
      {reasons.length > 0 && (
        <Card title={COPY.reasons}>
          <ul className="wa-counts" data-testid="wa-native-reasons">
            {reasons.map(([key, count]) => (
              <li key={key} data-reason={key}>
                <span>{waReasonText(key)}</span>
                <strong>{count}</strong>
              </li>
            ))}
          </ul>
          {stats.reasons.outcome_unknown ? (
            <p className="muted wa-small">{COPY.unknownOutcome}</p>
          ) : null}
        </Card>
      )}
      {dryRun && <DryRunCard result={dryRun} />}
      {live && (
        <Card title={COPY.controls} data-testid="wa-native-controls">
          <p className="muted">{COPY.controlsHint}</p>
          {campaign.status === "paused" && (
            <Field label={COPY.resumeNote} hint={COPY.resumeNoteHint} required>
              {(control) => (
                <textarea
                  {...control}
                  dir="auto"
                  rows={2}
                  maxLength={4000}
                  data-testid="wa-native-resume-note"
                  value={note}
                  placeholder={COPY.resumeNotePlaceholder}
                  onChange={(event) => setNote(event.target.value)}
                />
              )}
            </Field>
          )}
          <div className="action-row">
            {editable && (
              <>
                <Button
                  variant="quiet"
                  data-testid="wa-native-dry-run"
                  disabled={busy !== null}
                  onClick={runDry}
                >
                  {busy === "dry-run" ? COPY.dryRunBusy : COPY.dryRun}
                </Button>
                <Button
                  data-testid="wa-native-start"
                  disabled={
                    busy !== null || campaign.template_status !== "approved"
                  }
                  onClick={() => act("start")}
                >
                  {COPY.start}
                </Button>
              </>
            )}
            {campaign.status === "running" && (
              <Button
                variant="quiet"
                data-testid="wa-native-pause"
                disabled={busy !== null}
                onClick={() => act("pause")}
              >
                {COPY.pause}
              </Button>
            )}
            {campaign.status === "paused" && (
              <Button
                data-testid="wa-native-resume"
                disabled={busy !== null || !note.trim()}
                onClick={() => act("resume")}
              >
                {COPY.resume}
              </Button>
            )}
            <ConfirmAction
              testId="wa-native-cancel"
              title={COPY.cancelTitle}
              description={COPY.cancelBody}
              confirmLabel={COPY.cancel}
              disabled={busy !== null}
              onConfirm={() => act("cancel")}
            >
              {COPY.cancel}
            </ConfirmAction>
          </div>
        </Card>
      )}
      {toast && <Toast message={toast} onDismiss={() => setToast(null)} />}
    </div>
  );
}

function ReasonList({
  reasons,
  testId,
}: {
  reasons: Record<string, number>;
  testId: string;
}) {
  const rows = Object.entries(reasons);
  if (rows.length === 0) return null;
  return (
    <ul className="wa-counts" data-testid={testId}>
      {rows.map(([key, count]) => (
        <li key={key}>
          <span>{waReasonText(key)}</span>
          <strong>{count}</strong>
        </li>
      ))}
    </ul>
  );
}

function DryRunCard({ result }: { result: WaDryRun }) {
  return (
    <Card title={COPY.dryRunTitle} data-testid="wa-native-dry-run-result">
      <div className="wa-metrics wa-metrics-4">
        <StatCard
          label={COPY.dryRunEligible}
          value={result.eligible}
          icon="check"
          iconTone="success"
        />
        <StatCard
          label={COPY.dryRunSkipped}
          value={result.terminal_skips.count}
          icon="minus"
          iconTone="human"
        />
        <StatCard
          label={COPY.dryRunBlocked}
          value={result.deferrable_blocks.count}
          icon="clock"
          iconTone="warning"
        />
        <StatCard
          label={COPY.dryRunDays}
          value={result.estimated_days_to_finish}
          icon="insights"
          iconTone="indigo"
        />
      </div>
      <ReasonList
        reasons={result.terminal_skips.reasons}
        testId="wa-native-dry-skips"
      />
      <ReasonList
        reasons={result.deferrable_blocks.reasons}
        testId="wa-native-dry-blocks"
      />
      <p className="muted wa-small">
        {COPY.dryRunCap(result.used_in_rolling_24h, result.daily_cap)}
      </p>
    </Card>
  );
}

/* ---- create ---------------------------------------------------------------------------- */

type VariableRow = { source: WaVariableSpec["source"]; text: string };

export function WhatsappCampaignForm({ tenantId }: { tenantId: string }) {
  const listHref = `/app/${tenantId}/whatsapp/campaigns`;
  const { state, reload } = useMetaResource(
    () => listWaHealth(tenantId),
    tenantId,
  );
  return (
    <div className="wa-stack" data-testid="wa-native-campaign-form">
      <PageHeader
        eyebrow={
          <LinkButton href={listHref} variant="ghost" icon="arrow-left">
            {COPY.back}
          </LinkButton>
        }
        title={COPY.form.title}
        purpose={COPY.form.purpose}
      />
      <MetaStateView
        state={state}
        onRetry={reload}
        homeHref={listHref}
        isEmpty={(rows) => rows.length === 0}
        emptyMessage={COPY.noNumber}
        emptyAction={
          <LinkButton href={`/app/${tenantId}/channels#whatsapp`}>
            {COPY.openChannels}
          </LinkButton>
        }
      >
        {(numbers) => <CampaignFields tenantId={tenantId} numbers={numbers} />}
      </MetaStateView>
    </div>
  );
}

function CampaignFields({
  tenantId,
  numbers,
}: {
  tenantId: string;
  numbers: WaHealth[];
}) {
  const router = useRouter();
  const F = COPY.form;
  const [accountId, setAccountId] = useState(numbers[0].account_id);
  const [name, setName] = useState("");
  const [template, setTemplate] = useState("");
  const [language, setLanguage] = useState("en_US");
  const [throttle, setThrottle] = useState("30");
  const [schedule, setSchedule] = useState("");
  const [variables, setVariables] = useState<VariableRow[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const templateValid = /^[a-z0-9_]+$/.test(template);
  const languageValid = /^[A-Za-z_]{2,15}$/.test(language);
  const throttleValue = Number(throttle);
  const throttleValid =
    Number.isInteger(throttleValue) &&
    throttleValue >= 1 &&
    throttleValue <= 1000;
  const variablesValid = variables.every((row) => row.text.trim());
  const valid =
    name.trim() &&
    templateValid &&
    languageValid &&
    throttleValid &&
    variablesValid;

  function setRow(index: number, patch: Partial<VariableRow>) {
    setVariables((rows) =>
      rows.map((row, i) => (i === index ? { ...row, ...patch } : row)),
    );
  }

  async function submit() {
    setBusy(true);
    setError(null);
    const mapping: Record<string, WaVariableSpec> = {};
    variables.forEach((row, index) => {
      mapping[String(index + 1)] =
        row.source === "literal"
          ? { source: "literal", value: row.text.trim() }
          : { source: "contact.display_name", fallback: row.text.trim() };
    });
    try {
      const created = await createWaCampaign(tenantId, {
        account_id: accountId,
        name: name.trim(),
        template_name: template,
        template_language: language,
        throttle_per_minute: throttleValue,
        scheduled_at: schedule ? new Date(schedule).toISOString() : null,
        variable_mapping: mapping,
      });
      router.push(`/app/${tenantId}/whatsapp/campaigns/${created.id}`);
    } catch (caught) {
      setError(actionError(caught, F.failed));
      setBusy(false);
    }
  }

  return (
    <Card>
      {error && <Notice message={error} tone="error" scope="item" />}
      <div className="wa-form">
        <div className="wa-two">
          <Field label={F.name} required>
            {(control) => (
              <input
                {...control}
                dir="auto"
                maxLength={255}
                data-testid="wa-native-form-name"
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            )}
          </Field>
          <Field label={F.number} required>
            {(control) => (
              <select
                {...control}
                dir="auto"
                data-testid="wa-native-form-number"
                value={accountId}
                onChange={(event) => setAccountId(event.target.value)}
              >
                {numbers.map((row) => (
                  <option key={row.account_id} value={row.account_id}>
                    {row.display_name || row.phone_number_id}
                  </option>
                ))}
              </select>
            )}
          </Field>
        </div>
        <div className="wa-two">
          <Field
            label={F.template}
            hint={F.templateHint}
            required
            error={template && !templateValid ? F.templateHint : undefined}
          >
            {(control) => (
              <input
                {...control}
                dir="ltr"
                maxLength={512}
                data-testid="wa-native-form-template"
                value={template}
                placeholder="spring_offer"
                onChange={(event) => setTemplate(event.target.value.trim())}
              />
            )}
          </Field>
          <Field label={F.language} hint={F.languageHint} required>
            {(control) => (
              <input
                {...control}
                dir="ltr"
                maxLength={15}
                data-testid="wa-native-form-language"
                value={language}
                onChange={(event) => setLanguage(event.target.value.trim())}
              />
            )}
          </Field>
        </div>
        <div className="wa-two">
          <Field label={F.throttle} hint={F.throttleHint} required>
            {(control) => (
              <input
                {...control}
                type="number"
                min="1"
                max="1000"
                dir="ltr"
                data-testid="wa-native-form-throttle"
                value={throttle}
                onChange={(event) => setThrottle(event.target.value)}
              />
            )}
          </Field>
          <Field label={F.schedule} hint={F.scheduleHint}>
            {(control) => (
              <input
                {...control}
                type="datetime-local"
                dir="ltr"
                data-testid="wa-native-form-schedule"
                value={schedule}
                onChange={(event) => setSchedule(event.target.value)}
              />
            )}
          </Field>
        </div>
        <fieldset className="wa-form" data-testid="wa-native-form-variables">
          <legend>{F.variables}</legend>
          <p className="field-hint">{F.variablesHint}</p>
          {variables.map((row, index) => (
            <div className="wa-two" key={index}>
              <Field label={F.variable(index + 1)}>
                {(control) => (
                  <select
                    {...control}
                    value={row.source}
                    data-testid={`wa-native-var-source-${index + 1}`}
                    onChange={(event) =>
                      setRow(index, {
                        source: event.target.value as VariableRow["source"],
                      })
                    }
                  >
                    <option value="literal">{F.sourceLiteral}</option>
                    <option value="contact.display_name">
                      {F.sourceContact}
                    </option>
                  </select>
                )}
              </Field>
              <Field
                label={row.source === "literal" ? F.value : F.fallback}
                required
              >
                {(control) => (
                  <input
                    {...control}
                    dir="auto"
                    data-testid={`wa-native-var-text-${index + 1}`}
                    value={row.text}
                    onChange={(event) =>
                      setRow(index, { text: event.target.value })
                    }
                  />
                )}
              </Field>
            </div>
          ))}
          <div className="action-row">
            <Button
              variant="quiet"
              data-testid="wa-native-var-add"
              onClick={() =>
                setVariables((rows) => [
                  ...rows,
                  { source: "contact.display_name", text: "" },
                ])
              }
            >
              {F.addVariable}
            </Button>
            {variables.length > 0 && (
              <Button
                variant="quiet"
                onClick={() => setVariables((rows) => rows.slice(0, -1))}
              >
                {F.removeVariable}
              </Button>
            )}
          </div>
        </fieldset>
        <div className="action-row">
          <LinkButton
            href={`/app/${tenantId}/whatsapp/campaigns`}
            variant="ghost"
          >
            {F.cancel}
          </LinkButton>
          <Button
            data-testid="wa-native-form-submit"
            disabled={!valid || busy}
            onClick={submit}
          >
            {busy ? F.submitBusy : F.submit}
          </Button>
        </div>
      </div>
    </Card>
  );
}
