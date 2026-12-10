"use client";

/**
 * Phase B4 lock states (hidden while ENTITLEMENTS_ENFORCED is off): the locked badge, the
 * "payment needed" screen and the shell banner. Display only; the API decides.
 */
import { Icon } from "./icons";
import { BILLING_COPY, isLocked, type Entitlements } from "./billing";
import { Card, LinkButton } from "./ui";

import "@/app/billing-screen.css";

/** Small "Locked" marker next to a feature the plan (or payment state) does not allow. */
export function LockedBadge({
  status,
  feature,
}: {
  status: Entitlements | null;
  feature: string;
}) {
  if (!isLocked(status, feature)) return null;
  const label = status?.labels[feature] ?? feature;
  return (
    <span
      className="locked-badge"
      data-testid={`locked-badge-${feature}`}
      title={`${label}: ${BILLING_COPY.lockedBadgeTitle}`}
    >
      <Icon name="lock" size={12} />
      <span>{BILLING_COPY.lockedBadge}</span>
      <span className="sr-only">
        {` (${label}: ${BILLING_COPY.lockedBadgeTitle})`}
      </span>
    </span>
  );
}

/** Full "payment needed" screen; the Owner gets the way to Billing. */
export function PaymentNeededScreen({
  tenantId,
  isOwner,
}: {
  tenantId: string;
  isOwner: boolean;
}) {
  return (
    <Card className="payment-needed" data-testid="payment-needed">
      <span className="payment-needed-symbol" aria-hidden="true">
        <Icon name="lock" size={22} />
      </span>
      <h2>{BILLING_COPY.paymentTitle}</h2>
      <p className="muted">{BILLING_COPY.paymentBody}</p>
      <p>{isOwner ? BILLING_COPY.paymentOwner : BILLING_COPY.paymentOthers}</p>
      <div className="payment-needed-actions">
        {isOwner && (
          <LinkButton
            href={`/app/${tenantId}/settings/billing`}
            variant="primary"
          >
            Open Billing
          </LinkButton>
        )}
        <LinkButton href={`/app/${tenantId}/settings/upgrade`}>
          See plans
        </LinkButton>
      </div>
    </Card>
  );
}

/** One line under the header: payment needed (locked) or overdue (grace). */
export function BillingBanner({
  tenantId,
  status,
}: {
  tenantId: string;
  status: Entitlements | null;
}) {
  if (!status) return null;
  if (status.locked)
    return (
      <div
        className="billing-banner"
        data-tone="danger"
        role="status"
        data-testid="billing-banner"
      >
        <div>
          <strong>{BILLING_COPY.paymentTitle}.</strong>{" "}
          <span>{BILLING_COPY.paymentBody}</span>
        </div>
        <LinkButton href={`/app/${tenantId}/settings/payment-needed`} size="sm">
          What to do
        </LinkButton>
      </div>
    );
  if (status.lifecycle_state === "past_due")
    return (
      <div
        className="billing-banner"
        data-tone="warning"
        role="status"
        data-testid="billing-banner"
      >
        <div>
          <strong>{BILLING_COPY.pastDueTitle}.</strong>{" "}
          <span>{BILLING_COPY.pastDueBody}</span>
        </div>
      </div>
    );
  return null;
}
