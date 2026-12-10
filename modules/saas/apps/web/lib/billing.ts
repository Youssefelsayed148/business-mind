"use client";

/**
 * Phase B4: plan and payment state for the client app (built, hidden).
 *
 * `GET /tenants/{id}/entitlements` answers only while ENTITLEMENTS_ENFORCED is on; with it
 * off it is a 404 and every lock screen stays hidden. Any failure counts as "off": the
 * API is the real gate (gated routes answer 402 PAYMENT_REQUIRED or 403 PLAN_LOCKED).
 */
import { useEffect, useState } from "react";

import { api } from "./api";

export type LifecycleState =
  "trial" | "payment_required" | "active" | "past_due" | "suspended";

export interface Entitlements {
  enforced: true;
  placeholder: boolean;
  plan_label: string;
  lifecycle_state: LifecycleState;
  /** payment_required or suspended: gated features answer 402. */
  locked: boolean;
  entitlements: Record<string, boolean>;
  labels: Record<string, string>;
  plans: Record<string, string[]>;
}

export const BILLING_COPY = {
  lockedBadge: "Locked",
  lockedBadgeTitle: "Not included in your plan",
  paymentTitle: "Payment needed",
  paymentBody:
    "Some features are paused until this organization's payment is sorted out. Your conversations and data are safe.",
  paymentOwner: "Open Billing to see what is needed.",
  paymentOthers: "Ask your organization's Owner to open Billing.",
  pastDueTitle: "Payment overdue",
  pastDueBody:
    "Everything still works for now. The Owner can check Billing to keep it that way.",
  notAvailable: "Plans and billing are not turned on for this organization.",
  ownerOnly: "Only the organization's Owner can open Billing.",
  noProvider:
    "Online payment is not set up yet. Platform staff will contact you about your plan.",
} as const;

export const LIFECYCLE_LABEL: Record<LifecycleState, string> = {
  trial: "Trial",
  payment_required: "Payment needed",
  active: "Active",
  past_due: "Payment overdue",
  suspended: "Suspended",
};

export function planName(label: string): string {
  return label ? label[0].toUpperCase() + label.slice(1) : label;
}

/**
 * The entitlement state; `null` while enforcement is off (the API answers 404). `error` is
 * true for any other failure (the shell then shows nothing; pages show their error state).
 */
export async function getEntitlements(
  tenantId: string,
): Promise<{ status: Entitlements | null; error: boolean }> {
  try {
    const status = await api<Entitlements>(`tenants/${tenantId}/entitlements`);
    return { status: status?.enforced === true ? status : null, error: false };
  } catch (caught) {
    return {
      status: null,
      error: (caught as { status?: number }).status !== 404,
    };
  }
}

export function useEntitlements(tenantId: string | undefined): {
  status: Entitlements | null;
  loading: boolean;
  error: boolean;
  reload: () => void;
} {
  const [attempt, setAttempt] = useState(0);
  const [answer, setAnswer] = useState<{
    key: string;
    status: Entitlements | null;
    error: boolean;
  } | null>(null);
  const key = `${tenantId ?? ""}#${attempt}`;
  useEffect(() => {
    if (!tenantId) return;
    let live = true;
    void getEntitlements(tenantId).then((result) => {
      if (live) setAnswer({ key, ...result });
    });
    return () => {
      live = false;
    };
  }, [tenantId, key]);
  const reload = () => setAttempt((value) => value + 1);
  if (!tenantId) return { status: null, loading: false, error: false, reload };
  if (!answer || answer.key !== key)
    return { status: null, loading: true, error: false, reload };
  return { status: answer.status, loading: false, error: answer.error, reload };
}

/** True when enforcement is on and the plan does not include `key`. */
export function isLocked(status: Entitlements | null, key: string): boolean {
  return !!status && (status.locked || status.entitlements[key] === false);
}
