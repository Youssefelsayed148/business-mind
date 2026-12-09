"use client";

import { useParams } from "next/navigation";

import {
  BILLING_COPY,
  LIFECYCLE_LABEL,
  planName,
  useEntitlements,
} from "@/lib/billing";
import { PaymentNeededScreen } from "@/lib/billing-ui";
import { useSession } from "@/lib/session";
import {
  Card,
  Empty,
  LinkButton,
  Loading,
  Notice,
  PageHeader,
  StatusBadge,
} from "@/lib/ui";
import { useOrgRole } from "@/lib/use-org-role";

import "@/app/billing-screen.css";
import "@/app/team-screen.css";

/**
 * Phase B4 Owner-only billing page shell. No provider is chosen (D1), so there is no payment
 * method, invoice or checkout yet: only the plan and the organization's payment state.
 * Platform staff may open it in the support view. The API stays the real gate.
 */
export default function BillingPage() {
  const { tenant: tenantId } = useParams<{ tenant: string }>();
  const { me } = useSession();
  const { role, loading: roleLoading } = useOrgRole(tenantId);
  const { status, loading, error, reload } = useEntitlements(tenantId);
  if (loading || roleLoading) return <Loading label="Loading billing..." />;
  if (error)
    return (
      <Notice
        tone="error"
        message="Could not load billing."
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
  const isOwner = role === "owner";
  if (!isOwner && !me?.is_platform_staff)
    return (
      <div data-testid="billing-forbidden">
        <Notice message={BILLING_COPY.ownerOnly} />
      </div>
    );
  return (
    <main className="billing-page team-page" data-testid="billing-page">
      <PageHeader
        eyebrow="Settings"
        title="Billing"
        purpose="Your plan and the organization's payment state."
        actions={
          <LinkButton href={`/app/${tenantId}/settings/upgrade`}>
            See plans
          </LinkButton>
        }
      />
      {status.locked && (
        <PaymentNeededScreen tenantId={tenantId} isOwner={isOwner} />
      )}
      <Card title="Subscription">
        <dl className="billing-facts">
          <dt>Plan</dt>
          <dd data-testid="billing-plan">{planName(status.plan_label)}</dd>
          <dt>Status</dt>
          <dd>
            <StatusBadge
              value={status.lifecycle_state}
              tone={
                status.locked
                  ? "danger"
                  : status.lifecycle_state === "past_due"
                    ? "warning"
                    : "success"
              }
              data-testid="billing-state"
            >
              {LIFECYCLE_LABEL[status.lifecycle_state]}
            </StatusBadge>
          </dd>
          <dt>Payment method</dt>
          <dd>Not set up</dd>
        </dl>
      </Card>
      <Notice message={BILLING_COPY.noProvider} />
    </main>
  );
}
