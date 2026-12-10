"use client";

import Link from "next/link";
import { useParams } from "next/navigation";

import { useMetaNative } from "@/lib/meta";
import { AutomationDetailView, MetaLoading } from "@/lib/meta/components";
import { orgRoleSatisfies } from "@/lib/org-role";
import { Empty, PageHeader } from "@/lib/ui";
import { useOrgRole } from "@/lib/use-org-role";

/**
 * One native comment automation (D4a): stats, keywords, a dry-run test, on/off and the run
 * log. Everyone reads and tests; Managers and up change it; Admins and up delete it. With
 * `meta_native` off there is no native automation to show, so it points back to the list.
 */
export default function AutomationDetailPage() {
  const params = useParams<{ tenant: string; automationId: string }>();
  const tenantId = params.tenant;
  const { role, loading } = useOrgRole(tenantId);
  const flag = useMetaNative();
  const list = `/app/${tenantId}/automations`;
  if (flag.loading || loading) return <MetaLoading />;
  return (
    <>
      <PageHeader
        title="Automation"
        purpose="What this automation answers, what it sends and what it did."
      />
      {flag.enabled ? (
        <AutomationDetailView
          tenantId={tenantId}
          automationId={params.automationId}
          canManage={orgRoleSatisfies(role, "manager")}
          canDelete={orgRoleSatisfies(role, "admin")}
        />
      ) : (
        <Empty>
          This automation is not available here.{" "}
          <Link href={list}>Go to Automations</Link>
        </Empty>
      )}
    </>
  );
}
