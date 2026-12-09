"use client";

import { useParams } from "next/navigation";

import { BILLING_COPY, useEntitlements } from "@/lib/billing";
import { PaymentNeededScreen } from "@/lib/billing-ui";
import { Empty, Loading, Notice } from "@/lib/ui";
import { useOrgRole } from "@/lib/use-org-role";

import "@/app/team-screen.css";

/** Phase B4 "payment needed" screen (shown from the shell banner while the organization is locked). */
export default function PaymentNeededPage() {
  const { tenant: tenantId } = useParams<{ tenant: string }>();
  const { role, loading: roleLoading } = useOrgRole(tenantId);
  const { status, loading, error, reload } = useEntitlements(tenantId);
  if (loading || roleLoading) return <Loading />;
  if (error)
    return (
      <Notice
        tone="error"
        message="Could not load the payment state."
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
  return (
    <main className="billing-page team-page">
      {status.locked ? (
        <PaymentNeededScreen tenantId={tenantId} isOwner={role === "owner"} />
      ) : (
        <div data-testid="payment-in-order">
          <Empty>No payment is needed. Everything is in order.</Empty>
        </div>
      )}
    </main>
  );
}
