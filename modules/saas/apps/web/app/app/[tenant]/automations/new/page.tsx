"use client";

import { useParams, useSearchParams } from "next/navigation";

import { BackLink } from "@/components/app/automations/back-link";
import { NewAutomation } from "@/components/app/automations/new-automation";
import { useMetaNative } from "@/lib/meta";
import { MetaLoading } from "@/lib/meta/components";
import { orgRoleSatisfies } from "@/lib/org-role";
import { Empty, PageHeader } from "@/lib/ui";
import { useOrgRole } from "@/lib/use-org-role";

/**
 * Create a native automation. Managers and up only (the API checks the same). With
 * `meta_native` off there is nothing to create here, so it points back to the list.
 */
export default function NewAutomationPage() {
  const params = useParams<{ tenant: string }>();
  const tenantId = params.tenant;
  const platform = useSearchParams().get("platform");
  const { role, loading } = useOrgRole(tenantId);
  const flag = useMetaNative();
  const list = `/app/${tenantId}/automations`;
  if (flag.loading || loading) return <MetaLoading />;
  const allowed = flag.enabled && orgRoleSatisfies(role, "manager");
  return (
    <>
      <PageHeader
        title="New automation"
        purpose="Choose what it does and what it says. Comment automations are saved as a draft."
      />
      <p data-slot="back-row" className="m-0 mb-3">
        <BackLink href={list} />
      </p>
      {allowed ? (
        <NewAutomation
          tenantId={tenantId}
          preferredPlatform={
            platform === "instagram" || platform === "facebook"
              ? platform
              : undefined
          }
        />
      ) : (
        <Empty>
          {flag.enabled
            ? "Only a Manager or above can create an automation."
            : "New automations are not available here."}
        </Empty>
      )}
    </>
  );
}
