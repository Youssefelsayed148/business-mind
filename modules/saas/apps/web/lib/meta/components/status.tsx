"use client";

import { StatusPill, type StatusTone } from "../../ui";
import { META_COPY } from "../copy";
import type { MetaAccountStatus, MetaDeliveryStatus } from "../types";

const HEALTH_TONE: Record<MetaAccountStatus, StatusTone> = {
  connected: "success",
  needs_reauth: "warning",
  disconnected: "neutral",
};

const DELIVERY_TONE: Record<MetaDeliveryStatus, StatusTone> = {
  queued: "info",
  sent: "info",
  delivered: "success",
  read: "success",
  failed: "danger",
};

/** Connection health of a channel account: icon plus text, never colour alone. */
export function MetaHealthBadge({ status }: { status: MetaAccountStatus }) {
  return (
    <StatusPill
      tone={HEALTH_TONE[status] ?? "neutral"}
      data-testid="meta-health"
      data-status={status}
    >
      {META_COPY.accountStatus[status] ?? status}
    </StatusPill>
  );
}

/** Delivery state of one outbound message: icon plus text, never colour alone. */
export function MetaDeliveryLabel({ status }: { status: MetaDeliveryStatus }) {
  return (
    <StatusPill
      tone={DELIVERY_TONE[status] ?? "neutral"}
      data-testid="meta-delivery"
      data-status={status}
    >
      {META_COPY.deliveryStatus[status] ?? status}
    </StatusPill>
  );
}
