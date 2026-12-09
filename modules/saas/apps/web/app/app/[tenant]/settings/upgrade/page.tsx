"use client";

import { useParams } from "next/navigation";

import {
  BILLING_COPY,
  LIFECYCLE_LABEL,
  planName,
  useEntitlements,
} from "@/lib/billing";
import { Icon } from "@/lib/icons";
import {
  Card,
  Empty,
  Loading,
  Notice,
  PageHeader,
  StatusBadge,
} from "@/lib/ui";

import "@/app/billing-screen.css";
import "@/app/team-screen.css";

/** Phase B4 upgrade page shell: what each PLACEHOLDER plan unlocks. No checkout (D1 open). */
export default function UpgradePage() {
  const { tenant: tenantId } = useParams<{ tenant: string }>();
  const { status, loading, error, reload } = useEntitlements(tenantId);
  if (loading) return <Loading label="Loading plans..." />;
  if (error)
    return (
      <Notice
        tone="error"
        message="Could not load plans."
        onRetry={reload}
        retryLabel="Try again"
      />
    );
  if (!status)
    return (
      <div data-testid="billing-not-available">
        <Empty>{BILLING_COPY.notAvailable}</Empty>
      </div>
    );
  const features = Object.entries(status.labels);
  return (
    <main className="billing-page team-page" data-testid="upgrade-page">
      <PageHeader
        eyebrow="Settings"
        title="Plans"
        purpose="What each plan includes."
      />
      <p>
        Current plan: <strong>{planName(status.plan_label)}</strong>{" "}
        <StatusBadge
          value={status.lifecycle_state}
          tone={
            status.locked
              ? "danger"
              : status.lifecycle_state === "past_due"
                ? "warning"
                : "success"
          }
        >
          {LIFECYCLE_LABEL[status.lifecycle_state]}
        </StatusBadge>
      </p>
      <div className="plan-grid">
        {Object.entries(status.plans).map(([label, keys]) => {
          const current = label === status.plan_label;
          return (
            <Card
              key={label}
              title={planName(label)}
              className="plan-card"
              data-current={current}
              data-testid={`plan-${label}`}
              actions={
                current ? (
                  <StatusBadge value="current" tone="info">
                    Current
                  </StatusBadge>
                ) : undefined
              }
            >
              <ul className="plan-features">
                {features.map(([key, name]) => {
                  const included = keys.includes(key);
                  return (
                    <li key={key} data-included={included}>
                      <Icon name={included ? "check" : "lock"} size={14} />
                      <span>{name}</span>
                      <span className="sr-only">
                        {included ? " (included)" : " (not included)"}
                      </span>
                    </li>
                  );
                })}
              </ul>
            </Card>
          );
        })}
      </div>
      <Notice message={BILLING_COPY.noProvider} />
    </main>
  );
}
