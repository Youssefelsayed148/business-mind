"use client";

import { useParams } from "next/navigation";

import { useMetaNative } from "@/lib/meta";
import {
  MetaFailureView,
  MetaLoading,
  NativeAutomationsList,
} from "@/lib/meta/components";
import { orgRoleSatisfies } from "@/lib/org-role";
import { PageHeader } from "@/lib/ui";
import { useOrgRole } from "@/lib/use-org-role";

/** Instagram comment automations (D5c): the native Automations list, on its Instagram tab. */
export default function InstagramAutomationsPage() {
  const params = useParams<{ tenant: string }>();
  const tenantId = params.tenant;
  const { role, loading } = useOrgRole(tenantId);
  const flag = useMetaNative();
  if (flag.loading || loading) return <MetaLoading />;
  if (!flag.enabled)
    return <MetaFailureView failure="not_available" homeHref={`/app/${tenantId}`} />;
  return (
    <>
      <PageHeader
        title="Instagram automations"
        purpose="When someone comments a keyword on your posts, they get a private message, optionally after following you."
      />
      <NativeAutomationsList
        tenantId={tenantId}
        canManage={orgRoleSatisfies(role, "manager")}
        initialPlatform="instagram"
      />
    </>
  );
}
