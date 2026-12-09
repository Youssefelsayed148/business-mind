"use client";

/**
 * Native WhatsApp outreach health (Phase D, D2c): per number the quality rating, messaging
 * tier, 24-hour sends against the daily cap, the last health check, why campaigns are
 * blocked, a manual refresh, and the outreach settings (consent and cap rules).
 */
import { useState } from "react";

import {
  Button,
  Card,
  Field,
  Notice,
  PageHeader,
  StatCard,
  StatusPill,
  Switch,
  Toast,
} from "../../ui";
import { MetaError } from "../client";
import { META_COPY } from "../copy";
import { useMetaResource } from "../hooks";
import {
  listWaHealth,
  refreshWaHealth,
  updateWaOutreachSettings,
  type WaHealth,
} from "../whatsapp-campaigns";
import { MetaStateView } from "./states";
import { waReasonText } from "./whatsapp-campaigns";

import "@/app/whatsapp-screen.css";

const COPY = META_COPY.whatsappHealth;

function age(seconds: number | null): string {
  if (seconds == null) return COPY.never;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 1) return COPY.age.now;
  if (minutes < 60) return COPY.age.minutes(minutes);
  const hours = Math.floor(minutes / 60);
  return hours < 48
    ? COPY.age.hours(hours)
    : COPY.age.days(Math.floor(hours / 24));
}

export function WhatsappHealthPanel({ tenantId }: { tenantId: string }) {
  const { state, reload } = useMetaResource(
    () => listWaHealth(tenantId),
    tenantId,
  );
  const [toast, setToast] = useState<{
    message: string;
    tone: "info" | "error";
  } | null>(null);
  return (
    <div className="wa-stack" data-testid="wa-native-health">
      <PageHeader title={COPY.title} purpose={COPY.purpose} />
      <MetaStateView
        state={state}
        onRetry={reload}
        homeHref={`/app/${tenantId}`}
        loadingLabel={COPY.loading}
        isEmpty={(rows) => rows.length === 0}
        emptyMessage={COPY.empty}
      >
        {(rows) => (
          <div className="wa-stack">
            {rows.map((row) => (
              <NumberHealth
                key={`${row.account_id}:${row.health_checked_at ?? ""}:${row.daily_cap}:${row.ctwa_counts_as_consent}:${row.transactional_utility_attested}`}
                tenantId={tenantId}
                health={row}
                onChanged={reload}
                notify={(message, tone = "info") => setToast({ message, tone })}
              />
            ))}
          </div>
        )}
      </MetaStateView>
      {toast && (
        <Toast
          message={toast.message}
          tone={toast.tone}
          onDismiss={() => setToast(null)}
        />
      )}
    </div>
  );
}

function NumberHealth({
  tenantId,
  health,
  onChanged,
  notify,
}: {
  tenantId: string;
  health: WaHealth;
  onChanged: () => void;
  notify: (message: string, tone?: "info" | "error") => void;
}) {
  const [refreshing, setRefreshing] = useState(false);
  const title = health.display_name || health.phone_number_id;

  async function refresh() {
    setRefreshing(true);
    try {
      await refreshWaHealth(tenantId, health.account_id);
      notify(COPY.refreshQueued);
      window.setTimeout(onChanged, 3000);
    } catch (caught) {
      notify(
        caught instanceof MetaError && caught.status === 429 && caught.message
          ? caught.message
          : COPY.refreshFailed,
        "error",
      );
    } finally {
      setRefreshing(false);
    }
  }

  return (
    <Card
      title={<span dir="auto">{title}</span>}
      data-testid={`wa-native-health-${health.account_id}`}
      actions={
        <Button
          variant="quiet"
          data-testid="wa-native-health-refresh"
          disabled={refreshing}
          onClick={refresh}
        >
          {refreshing ? COPY.refreshBusy : COPY.refresh}
        </Button>
      }
    >
      <div className="wa-stack">
        <p>
          {health.blocked_reason ? (
            <StatusPill tone="warning" data-testid="wa-native-health-state">
              {COPY.blocked(waReasonText(health.blocked_reason))}
            </StatusPill>
          ) : (
            <StatusPill tone="success" data-testid="wa-native-health-state">
              {COPY.ready}
            </StatusPill>
          )}
        </p>
        {health.outreach_paused && (
          <div
            className="wa-banner"
            data-tone="warning"
            data-testid="wa-native-health-paused"
          >
            <div>
              <strong>{COPY.pausedTitle}</strong>
              <p dir="auto">
                {COPY.pausedReason(
                  waReasonText(
                    health.outreach_paused_reason || "outreach_paused",
                  ),
                )}
              </p>
              <p>{COPY.pausedHint}</p>
            </div>
          </div>
        )}
        <div className="wa-metrics wa-metrics-4">
          <StatCard
            label={COPY.quality}
            value={health.quality_rating || COPY.notAvailable}
            icon="shield"
            iconTone={health.quality_rating === "RED" ? "warning" : "success"}
            data-testid="wa-native-health-quality"
          />
          <StatCard
            label={COPY.tier}
            value={health.messaging_limit_tier || COPY.notAvailable}
            icon="insights"
            iconTone="indigo"
          />
          <StatCard
            label={COPY.sentToday}
            value={`${health.sent_recipient_count_24h} / ${health.daily_cap}`}
            icon="send"
            iconTone="sky"
            data-testid="wa-native-health-cap"
          />
          <StatCard
            label={COPY.freshness}
            value={age(health.health_age_seconds)}
            hint={
              health.health_checked_at
                ? new Date(health.health_checked_at).toLocaleString()
                : undefined
            }
            icon="clock"
            iconTone="teal"
          />
        </div>
        <SettingsForm
          tenantId={tenantId}
          health={health}
          onSaved={() => {
            notify(COPY.saved);
            onChanged();
          }}
        />
      </div>
    </Card>
  );
}

function SettingsForm({
  tenantId,
  health,
  onSaved,
}: {
  tenantId: string;
  health: WaHealth;
  onSaved: () => void;
}) {
  const [ctwa, setCtwa] = useState(health.ctwa_counts_as_consent);
  const [utility, setUtility] = useState(health.transactional_utility_attested);
  const [cap, setCap] = useState(String(health.daily_cap));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const capValue = Number(cap);
  const capValid =
    Number.isInteger(capValue) && capValue >= 1 && capValue <= 100000;

  async function save() {
    setBusy(true);
    setError(null);
    try {
      await updateWaOutreachSettings(tenantId, health.account_id, {
        ctwa_counts_as_consent: ctwa,
        transactional_utility_attested: utility,
        outreach_daily_cap: capValue,
      });
      onSaved();
    } catch {
      setError(COPY.saveFailed);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="wa-form" data-testid="wa-native-settings">
      <h3>{COPY.settings}</h3>
      {error && <Notice message={error} tone="error" scope="item" />}
      <Switch
        checked={ctwa}
        onChange={setCtwa}
        data-testid="wa-native-ctwa"
        label={COPY.ctwa}
        hint={COPY.ctwaHint}
      />
      <Switch
        checked={utility}
        onChange={setUtility}
        data-testid="wa-native-utility"
        label={COPY.utility}
        hint={COPY.utilityHint}
      />
      <Field
        label={COPY.cap}
        hint={COPY.capHint}
        error={capValid ? undefined : COPY.capHint}
      >
        {(control) => (
          <input
            {...control}
            type="number"
            min="1"
            max="100000"
            dir="ltr"
            data-testid="wa-native-cap"
            value={cap}
            onChange={(event) => setCap(event.target.value)}
          />
        )}
      </Field>
      <div className="action-row">
        <Button
          data-testid="wa-native-settings-save"
          disabled={busy || !capValid}
          onClick={save}
        >
          {busy ? COPY.saveBusy : COPY.save}
        </Button>
      </div>
    </section>
  );
}
