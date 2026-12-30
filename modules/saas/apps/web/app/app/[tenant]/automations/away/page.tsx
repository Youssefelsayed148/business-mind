"use client";

import { useParams } from "next/navigation";

import { AwayMessageForm } from "@/components/app/automations/away-message-form";
import { BackLink } from "@/components/app/automations/back-link";
import { orgRoleSatisfies } from "@/lib/org-role";
import { Loading, PageHeader } from "@/lib/ui";
import { useOrgRole } from "@/lib/use-org-role";

/** The away message. Everyone in the organization reads it; Managers and up change it. */
export default function AwayMessagePage() {
  const tenantId = useParams<{ tenant: string }>().tenant;
  const { role, loading } = useOrgRole(tenantId);
  return (
    <>
      <PageHeader
        title="Away message"
        purpose="Reply automatically to customers who write outside your working hours."
      />
      <p data-slot="back-row" className="m-0 mb-3">
        <BackLink href={`/app/${tenantId}/automations`} />
      </p>
      {loading ? (
        <Loading />
      ) : (
        <AwayMessageForm
          tenantId={tenantId}
          canManage={orgRoleSatisfies(role, "manager")}
        />
      )}
    </>
  );
}
