"use client";

import { useParams } from "next/navigation";

import { MetaLoading, NativeAutomationsList } from "@/lib/meta/components";
import { ScreenChecklist } from "@/lib/onboarding-checklist";
import { orgRoleSatisfies } from "@/lib/org-role";
import { PageHeader } from "@/lib/ui";
import { useOrgRole } from "@/lib/use-org-role";

/**
 * Comment automations of the organization (D4a, native: Facebook and Instagram). Everyone
 * reads; Managers and up change them. D8: the Many lists are gone; with META_NATIVE_ENABLED
 * off the list shows its not-available state.
 */
export default function AutomationsPage() {
  const params = useParams<{ tenant: string }>();
  const tenantId = params.tenant;
  const { role, loading } = useOrgRole(tenantId);
  if (loading) return <MetaLoading />;
  return (
    <>
      <ScreenChecklist tenant={tenantId} groups={["automations"]} />
      <PageHeader
        title="Automations"
        purpose="Comment automations: when someone comments a keyword, they get a private message."
      />
      <NativeAutomationsList
        tenantId={tenantId}
        canManage={orgRoleSatisfies(role, "manager")}
      />
    </>
  );
}
